import json
import os
import sys

from lib_py3.common import get_item_name_from_nbt
from lib_py3.common import parse_name_possibly_json
from lib_py3.common import update_plain_tag

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../quarry"))
from quarry.types.text_format import unformat_text
from quarry.types import nbt


class SubstitutionRule():
    """Base substitution rule for item replacements, used to preserve and edit data."""
    # Edit this for all new objects:
    name = "Undefined substitution rule"

    def __init__(self):
        """Local data storage"""

    def process(self, item_meta, item):
        """Edit the item name and ID before doing other replacements.

        Read the item details.
        Edit item name and ID here, and it will change
        which item NBT is used for replacements.

        Returns True if the rule changed the item itself, not only item_meta.
        """
        return False

    @classmethod
    def recursive_public_subclasses(cls):
        """Return a list of initialized subclasses, not listing subclasses starting with '_'.

        Should multiple subclasses need to be derived from another subclass,
        a base subclass whose name starts with '_' should be created so
        its children are returned, but not the base subclass itself.
        """
        result = []

        for subclass in cls.__subclasses__():
            name = subclass.__name__

            # Ignore subclasses that exist only as a parent to other subclasses
            if not name.startswith("_"):
                result.append(subclass())

            result += subclass.recursive_public_subclasses()

        return result

substitution_rules = []

################################################################################
# Substitution rules begin


class UpdateDirty(SubstitutionRule):
    """Rule to mark items modified by players dirty, so the plugin code updates their lore text, and to remove the
    Dirty tag from items players haven't modified

    Note: This is only useful for items that aren't in the loot tables.
    """
    name = "Mark player-modified items dirty and remove the Dirty tag from items players haven't modified"

    def process(self, item_meta, item):
        if not item.nbt.has_path('tag.Monumenta'):
            return False
        monumenta = item.tag.at_path('Monumenta').value

        if 'PlayerModified' in monumenta:
            # The game doesn't care where Dirty is in the compound, but compounds are written out in key order, so
            # where it goes decides the bytes saved. It goes last, where the old code (remove it from every item,
            # then add it back to player-modified ones) always put it, so the output stays byte-identical to the
            # old code's and the tests can compare saved bytes to tell whether an item changed
            dirty = monumenta.get('Dirty', None)
            if list(monumenta)[-1] == 'Dirty' and type(dirty) is nbt.TagByte and dirty.value == 1:
                return False
            monumenta.pop('Dirty', None)
            monumenta['Dirty'] = nbt.TagByte(1)
            return True

        if 'Dirty' not in monumenta:
            return False
        monumenta.pop('Dirty')
        if len(monumenta) == 0:
            item.tag.value.pop('Monumenta')
        return True


class NameUnnamedItems(SubstitutionRule):
    """Rule to apply a name to unnamed items"""
    name = "Name Unnamed Items"
    NAME_TABLE_INITIALIZED = False
    NAME_TABLE = {}

    @classmethod
    def _init_unnamed_items(cls):
        NameUnnamedItems.NAME_TABLE = {}
        # These two lists allow replacing items that are missing lore text and/or item names, which would otherwise be
        # ignored. The item NBT must match exactly with the exception of adding the name of the item for replacement
        # purposes, including the order of data in lists, and the exact raw json text strings
        # (formatting has the same capitalization, order, spaces, yada yada)

        # These items do not have display names in-game; the only difference from the items to be replaced should be the
        # addition of the display name for the sake of replacements. If the NBT otherwise matches exactly, the name and
        # lore text are set on the items before continuing with item updates.
        unnamed_chests = (
            # Blast Prot 100 boots again
            r'''{Items:[{Count:1b,Slot:13b,id:"minecraft:golden_boots",tag:{AttributeModifiers:[{Amount:1.0d,AttributeName:"minecraft:generic.armor_toughness",Name:"MMDummy",Operation:2,UUID:[I;0,0,0,0]}],Damage:0,Enchantments:[{id:"minecraft:power",lvl:1s}],HideFlags:3,Monumenta:{Stock:{Enchantments:{"Blast Protection":{Level:100}}}},display:{Name:'"Boots of Deleting"',Lore:['{"italic":false,"color":"gray","text":"Blast Protection C"}']},plain:{display:{Name:"Boots of Deleting",Lore:["Blast Protection C"]}}}}]}''',
        )

        # These items have no lore text, which means they're assumed to be on mobs and will be skipped to prevent them
        # from dropping or changing stats. Items that match exactly will be given a temporary line of lore so they can
        # be replaced.
        named_chests = (
        )

        for chest_mojangson in unnamed_chests:
            chest = nbt.TagCompound.from_mojangson(chest_mojangson)
            for unnamed_item in chest.iter_multipath('Items[]'):
                item_id = unnamed_item.at_path('id').value
                item_name = get_item_name_from_nbt(unnamed_item.at_path('tag'))
                item_tag = unnamed_item.at_path('tag').deep_copy()

                del item_tag.at_path('display').value['Name']
                if len(item_tag.at_path('display').value) == 0:
                    del item_tag.value['display']
                if item_tag.has_path('plain.display.Name'):
                    del item_tag.at_path('plain.display').value['Name']
                    if len(item_tag.at_path('plain.display').value) == 0:
                        del item_tag.at_path('plain').value['display']
                    if len(item_tag.at_path('plain').value) == 0:
                        del item_tag.value['plain']

                if item_id not in NameUnnamedItems.NAME_TABLE:
                    NameUnnamedItems.NAME_TABLE[item_id] = {}
                NameUnnamedItems.NAME_TABLE[item_id][item_tag] = item_name
                # If the tag is empty (tag:{}), also accept not having a `tag` tag.
                # Vanilla *usually* deletes empty tags, but sometimes fails to do so.
                if len(item_tag.value) == 0:
                    NameUnnamedItems.NAME_TABLE[item_id][None] = item_name

        for chest_mojangson in named_chests:
            chest = nbt.TagCompound.from_mojangson(chest_mojangson)
            for unnamed_item in chest.iter_multipath('Items[]'):
                item_id = unnamed_item.at_path('id').value
                item_name = get_item_name_from_nbt(unnamed_item.at_path('tag'))
                item_tag = unnamed_item.at_path('tag').deep_copy()

                if item_id not in NameUnnamedItems.NAME_TABLE:
                    NameUnnamedItems.NAME_TABLE[item_id] = {}
                NameUnnamedItems.NAME_TABLE[item_id][item_tag] = item_name
                if len(item_tag.value) == 0:
                    NameUnnamedItems.NAME_TABLE[item_id][None] = item_name

        NameUnnamedItems.NAME_TABLE_INITIALIZED = True

    def process(self, item_meta, item):
        if not NameUnnamedItems.NAME_TABLE_INITIALIZED:
            NameUnnamedItems._init_unnamed_items()

        item_map = NameUnnamedItems.NAME_TABLE.get(item_meta['id'], None)
        if item_map is None:
            return False
        item_tag = item.nbt.value.get('tag', None)
        if item_tag is None:
            new_name = item_map.get(None, None)
            if new_name is not None:
                item_meta['name'] = new_name
                item.nbt.value['tag'] = nbt.TagCompound({
                    'display': nbt.TagCompound({
                        'Name': nbt.TagString(json.dumps(new_name)),
                        'Lore': nbt.TagList([
                            nbt.TagString('"Dummy lore text for item replacements"')
                        ])
                    })
                })
                return True
            return False
        for tag_to_match, new_name in item_map.items():
            if item_tag == tag_to_match:
                item_meta['name'] = new_name
                if not item_tag.has_path('display'):
                    item_tag.value['display'] = nbt.TagCompound({})
                if not item_tag.has_path('display.Name'):
                    item_tag.at_path('display').value['Name'] = nbt.TagString(json.dumps(new_name))
                else:
                    item_tag.at_path('display.Name').value = json.dumps(new_name)
                if not item_tag.has_path('display.Lore'):
                    item_tag.at_path('display').value['Lore'] = nbt.TagList([])
                item_tag.at_path('display.Lore').value.append(nbt.TagString('"Dummy lore text for item replacements"'))
                return True
        return False


class FixBookTitles(SubstitutionRule):
    """Rule to identify books by title if the name is not set"""
    name = "Fix book titles"

    def process(self, item_meta, item):
        if item.nbt.has_path('tag.display.Name') or not item.nbt.has_path('tag.title'):
            return False
        title = item.tag.at_path('title').value
        item_meta['name'] = unformat_text(parse_name_possibly_json(title))
        return False


class FixBrokenSectionSymbols(SubstitutionRule):
    """Rule to fix section symbols with the wrong character encoding"""
    name = "Fix broken section symbols"

    @staticmethod
    def _fix(old_str):
        return old_str.replace(chr(0xfffd), chr(0xa7))

    def process(self, item_meta, item):
        # Name
        if not item.nbt.has_path('tag.display.Name'):
            return False
        changed = False
        name = item.tag.at_path('display.Name').value
        new_name = self._fix(name)
        if new_name != name:
            item.tag.at_path('display.Name').value = new_name
            changed = True
        item_meta['name'] = unformat_text(parse_name_possibly_json(new_name))

        # Lore lines
        for lore_line in item.tag.iter_multipath('display.Lore[]'):
            lore = lore_line.value
            new_lore = self._fix(lore)
            if new_lore != lore:
                lore_line.value = new_lore
                changed = True

        return changed


class FixDoubleJsonNames(SubstitutionRule):
    """Rule to fix item names that are json inside of json"""
    name = "Fixed json in json names"

    def process(self, item_meta, item):
        if not item.nbt.has_path('tag.display.Name'):
            return False
        name = item.tag.at_path('display.Name').value
        name_json = parse_name_possibly_json(name)
        name_json_json = parse_name_possibly_json(name_json)
        if name_json != name_json_json:
            item.tag.at_path('display.Name').value = name_json
            item_meta['name'] = unformat_text(name_json_json)
            return name_json != name
        return False


class FixEscapedNames(SubstitutionRule):
    """Rule to un-escape valid json characters"""
    name = "Fixed escaped characters in json names"

    def process(self, item_meta, item):
        if not item.nbt.has_path('tag.display.Name'):
            return False
        old_name = item.tag.at_path('display.Name').value
        name = old_name.replace(r"\\u0027", "'")
        name = name.replace(r"\\u00a7", "§")
        name_json = parse_name_possibly_json(name)
        item.tag.at_path('display.Name').value = name
        item_meta['name'] = unformat_text(name_json)
        return name != old_name


class FixPlainTag(SubstitutionRule):
    """Rule to update the plain tag"""
    name = "Fix the plain tag"

    def process(self, item_meta, item):
        """Note: This is only useful for items that aren't in the loot tables."""
        if item.nbt.has_path("tag"):
            return update_plain_tag(item.nbt.at_path("tag"))
        return False


class FixIdlessChests(SubstitutionRule):
    """Rule to fix chests with a BlockEntityTag but no BlockEntityTag.id value"""
    name = "Fix missing BlockEntityTag.id tags on chests"

    def process(self, item_meta, item):
        if not item.id in ("minecraft:chest", "chest"):
            return False
        if not item.nbt.has_path("tag.BlockEntityTag"):
            return False

        block_entity_tag = item.nbt.at_path("tag.BlockEntityTag")

        if block_entity_tag.has_path("id"):
            return False

        block_entity_tag.value["id"] = nbt.TagString("minecraft:chest")
        return True


class SubtituteItems(SubstitutionRule):
    """Rule to replace items by ID/name"""
    name = "Substitute the ID and name of items, ignoring other NBT"

    def __init__(self):
        super().__init__()
        self.replacements = {}

        for substitution in [
                # ["minecraft:example_item_id", "Example Name", "minecraft:new_id", "Example New Name"],
                # Any name:
                # ["minecraft:example_banned_item", always_equal, "minecraft:new_id", "Example New Name"],
                # No name:
                # ["minecraft:example_vanilla_item", None, "minecraft:new_id", "Example New Name"],
                # Example item type change:
                # ["minecraft:bow", "Blazing Crossbow", "minecraft:crossbow", "Blazing Crossbow"],
                # Boots of Deleting -> Infused Cloth Shoes
                ["minecraft:golden_boots", "Boots of Deleting", "minecraft:leather_boots", "Infused Cloth Shoes"],
                # Typo fix for Aggripa's Gearshredder
                ["minecraft:iron_sword", "Agrippa's Gearshredder", "minecraft:iron_sword", "Aggripa's Gearshredder"],
                # Please let this finally get rid of vanilla Suspicious Stews
                ["minecraft:suspicious_stew", None, "minecraft:suspicious_stew", "Dichen Specialty Stew"],
                # Remove the Extinguished Horseman's Head from April Fools
                ["minecraft:player_head", "Extinguished Horseman's Head", "minecraft:rotten_flesh", "Decayed Item"],
                # Weak Shield -> Rusty Shield
                ["minecraft:shield", "Weak Shield", "minecraft:shield", "Rusty Shield"],
                # Winter's Bounty golden helm -> golden pants
                    # removed due to the bot replacing vanity items on mobs for some reason
                # Swift Spritual Charm -> Swift Spiritual Charm
                ["minecraft:sunflower", "Swift Spritual Charm", "minecraft:sunflower", "Swift Spiritual Charm"],
                # Tormented Fragment base item change
                ["minecraft:netherrack", "Tormented Fragment", "minecraft:netherite_scrap", "Tormented Fragment"],
                # Orison -> Transcendent Charms
                ["minecraft:white_glazed_terracotta", "Lesser Orison Charm", "minecraft:large_amethyst_bud", "Lesser Transcendent Charm"],
                ["minecraft:white_glazed_terracotta", "Greater Orison Charm", "minecraft:large_amethyst_bud", "Greater Transcendent Charm"],
                ["minecraft:white_glazed_terracotta", "Explosive Orison Charm", "minecraft:large_amethyst_bud", "Explosive Transcendent Charm"],
                ["minecraft:white_glazed_terracotta", "Focused Orison Charm", "minecraft:large_amethyst_bud", "Explosive Transcendent Charm"],
                ["minecraft:white_glazed_terracotta", "Swift Orison Charm", "minecraft:large_amethyst_bud", "Swift Transcendent Charm"],
                # Thurible -> Sentinel Charms
                ["minecraft:glowstone_dust", "Lesser Thurible Charm", "minecraft:glowstone_dust", "Lesser Sentinel Charm"],
                ["minecraft:glowstone_dust", "Greater Thurible Charm", "minecraft:glowstone_dust", "Greater Sentinel Charm"],
                # Focused -> Swift for Sanctified Armor
                ["minecraft:large_amethyst_bud", "Focused Consecrated Charm", "minecraft:large_amethyst_bud", "Swift Consecrated Charm"],
                # Earthquake Staff Charm, new base item
                ["minecraft:warped_fungus_on_a_stick", "Earthquake Staff", "minecraft:pointed_dripstone", "Earthquake Staff"],
                # Fix Pride Launcher being loadable into crossbows by making it not a firework anymore
                ["minecraft:firework_rocket", "Pride Launcher", "minecraft:firework_star", "Pride Launcher"],
                # Rename Chargingbucks (at Charging's request)
                ["minecraft:paper", "Chargingbuck", "minecraft:paper", "Silverwool Share"],

                # Scout rework!

                # Whirling Blade -> Gale Shot
                ["minecraft:phantom_membrane", "Lesser Chakram Charm", "minecraft:bone_meal", "Lesser Charm of the Tempest"],
                ["minecraft:phantom_membrane", "Greater Chakram Charm", "minecraft:bone_meal", "Greater Charm of the Tempest"],
                ["minecraft:phantom_membrane", "Focused Chakram Charm", "minecraft:bone_meal", "Focused Charm of the Tempest"],
                ["minecraft:phantom_membrane", "Swift Chakram Charm", "minecraft:bone_meal", "Sedated Charm of the Tempest"],
                ["minecraft:phantom_membrane", "Strong Chakram Charm", "minecraft:bone_meal", "Sedated Charm of the Tempest"],
                ["minecraft:phantom_membrane", "Distant Chakram Charm", "minecraft:bone_meal", "Focused Charm of the Tempest"],

                # Pinning Shot -> Lockdown
                ["minecraft:skeleton_skull", "Lesser Charm of Pinning", "minecraft:ender_eye", "Lesser Charm of Precision"],
                ["minecraft:skeleton_skull", "Greater Charm of Pinning", "minecraft:ender_eye", "Greater Charm of Precision"],
                ["minecraft:skeleton_skull", "Focused Charm of Pinning", "minecraft:ender_eye", "Focused Charm of Precision"],
                ["minecraft:skeleton_skull", "Sedated Charm of Pinning", "minecraft:ender_eye", "Distant Charm of Precision"],

                # Split Arrow -> Quiver Storm
                ["minecraft:blaze_rod", "Lesser Splitting Charm", "minecraft:blaze_rod", "Lesser Barrage Charm"],
                ["minecraft:blaze_rod", "Greater Splitting Charm", "minecraft:blaze_rod", "Greater Barrage Charm"],
                ["minecraft:blaze_rod", "Focused Splitting Charm", "minecraft:blaze_rod", "Focused Barrage Charm"],

                # Eagle Eye -> Parting Shot
                ["minecraft:ender_eye", "Lesser Rapacious Charm", "minecraft:tripwire_hook", "Lesser Charm of Escape"],
                ["minecraft:ender_eye", "Greater Rapacious Charm", "minecraft:tripwire_hook", "Hasty Charm of Escape"],
                ["minecraft:ender_eye", "Empowered Rapacious Charm", "minecraft:tripwire_hook", "Sedated Charm of Escape"],
                
                # Swiftness charms removed, replaced with existing Tactical Maneuver charms
                ["minecraft:rabbit_foot", "Lesser Charm of Swiftness", "minecraft:string", "Lesser Stratagem Charm"],
                ["minecraft:rabbit_foot", "Greater Charm of Swiftness", "minecraft:string", "Greater Stratagem Charm"],

                # Sharpshooter charms removed, replaced with Lockdown charms
                ["minecraft:target", "Lesser Marksman's Charm", "minecraft:ender_eye", "Lesser Charm of Precision"],
                ["minecraft:target", "Greater Marksman's Charm", "minecraft:ender_eye", "Greater Charm of Precision"],
                ["minecraft:target", "Focused Marksman's Charm", "minecraft:ender_eye", "Focused Charm of Precision"],
                ["minecraft:target", "Sharpened Marksman's Charm", "minecraft:ender_eye", "Distant Charm of Precision"],

                # Renamed a Hunting Companion charm
                ["minecraft:feather", "Sedated Hunting Charm", "minecraft:feather", "Explosive Hunting Charm"],

                # Quickdraw -> Shrapnel Bomb
                ["minecraft:blaze_powder", "Lesser Quickshot Charm", "minecraft:flint", "Lesser Shattering Charm"],
                ["minecraft:blaze_powder", "Greater Quickshot Charm", "minecraft:flint", "Greater Shattering Charm"],
                ["minecraft:blaze_powder", "Focused Quickshot Charm", "minecraft:flint", "Focused Shattering Charm"],
                ["minecraft:blaze_powder", "Swift Quickshot Charm", "minecraft:flint", "Swift Shattering Charm"],

                # Swift Cuts -> Steel Trap
                ["minecraft:white_dye", "Lesser Charm of Dexterity", "minecraft:chain", "Lesser Charm of Trapping"],
                ["minecraft:white_dye", "Greater Charm of Dexterity", "minecraft:chain", "Greater Charm of Trapping"],


                # Remove the Surprise Gift in a Bag from Coalrupted Sierhaven
                ["minecraft:creeper_spawn_egg", "Surprise Gift in a Bag!", "minecraft:rotten_flesh", "Decayed Item"],

                # Century-Aged Liquor -> dragon breath
                ["minecraft:glass_bottle", "Century-Aged Liquor", "minecraft:dragon_breath", "Century-Aged Liquor"],
            

                # Shaman rework! Again!
                # Only 11 skills have lessers, compared to 13 on old Shaman, so some sets of lessers are being combined.
                # Additionally, some skills have more or less lessers than before, so are being redistributed.

                # Chain Lightning -> Totemic Projection
                ["minecraft:blaze_rod", "Lesser Charm of Shocking", "minecraft:slime_ball", "Lesser Projection Charm"],
                ["minecraft:blaze_rod", "Greater Charm of Shocking", "minecraft:slime_ball", "Greater Projection Charm"],
                ["minecraft:blaze_rod", "Focused Charm of Shocking", "minecraft:slime_ball", "Focused Projection Charm"],
                ["minecraft:blaze_rod", "Explosive Charm of Shocking", "minecraft:slime_ball", "Greater Projection Charm"],
                ["minecraft:blaze_rod", "Swift Charm of Shocking", "minecraft:slime_ball", "Swift Projection Charm"],

                # Spiritual Combos -> Attunement
                ["minecraft:amethyst_cluster", "Lesser Charm of Crystallization", "minecraft:chain", "Lesser Charm of Binding"],
                ["minecraft:amethyst_cluster", "Greater Charm of Crystallization", "minecraft:chain", "Greater Charm of Binding"],
                ["minecraft:amethyst_cluster", "Focused Charm of Crystallization", "minecraft:chain", "Focused Charm of Binding"],
                ["minecraft:amethyst_cluster", "Distant Charm of Crystallization", "minecraft:chain", "Greater Charm of Binding"],

                # Totemic Consecration -> Tempest's Call
                ["minecraft:candle", "Lesser Charm of Sanctification", "minecraft:string", "Lesser Charm of Torrents"],
                ["minecraft:candle", "Greater Charm of Sanctification", "minecraft:string", "Greater Charm of Torrents"],
                ["minecraft:candle", "Focused Charm of Sanctification", "minecraft:string", "Focused Charm of Torrents"],
                # this one goes to the next skill instead to even it out
                ["minecraft:candle", "Swift Charm of Sanctification", "minecraft:ender_eye", "Swift Maelstrom Charm"],

                # Spiritcatcher Orbs -> Cyclone
                ["minecraft:soul_lantern", "Lesser Spiriting Charm", "minecraft:ender_eye", "Lesser Maelstrom Charm"],
                ["minecraft:soul_lantern", "Greater Spiriting Charm", "minecraft:ender_eye", "Greater Maelstrom Charm"],
                ["minecraft:soul_lantern", "Focused Spiriting Charm", "minecraft:ender_eye", "Focused Maelstrom Charm"],
                ["minecraft:soul_lantern", "Explosive Spiriting Charm", "minecraft:ender_eye", "Explosive Maelstrom Charm"],
            
                # Decayed Totem -> Earthen Tremor
                ["minecraft:coal", "Lesser Charm of Shriveling", "minecraft:podzol", "Lesser Charm of Tremors"],
                ["minecraft:coal", "Greater Charm of Shriveling", "minecraft:podzol", "Greater Charm of Tremors"],
                ["minecraft:coal", "Focused Charm of Shriveling", "minecraft:podzol", "Focused Charm of Tremors"],
                ["minecraft:coal", "Explosive Charm of Shriveling", "minecraft:podzol", "Sedated Charm of Tremors"],
                ["minecraft:coal", "Swift Charm of Shriveling", "minecraft:podzol", "Greater Charm of Tremors"],

                # excess stuff where the name doesn't change but the number of lessers does
                ["minecraft:blaze_powder", "Swift Charm of Ignition", "minecraft:blaze_powder", "Greater Charm of Ignition"],
                ["minecraft:lightning_rod", "Swift Charm of Thundering", "minecraft:lightning_rod", "Greater Charm of Thundering"],
                ["minecraft:ghast_tear", "Swift Tide Charm", "minecraft:ghast_tear", "Greater Tide Charm"],
                ["minecraft:fire_charge", "Swift Charm of Destruction", "minecraft:fire_charge", "Greater Charm of Destruction"],
                ["minecraft:podzol", "Swift Charm of Tremors", "minecraft:podzol", "Sedated Charm of Tremors"],

                # Gale Shot -> Wind Bomb
                ["minecraft:bone_meal", "Lesser Charm of the Tempest", "minecraft:tnt", "Lesser Gale Charm"],
                ["minecraft:bone_meal", "Greater Charm of the Tempest", "minecraft:tnt", "Greater Gale Charm"],
                ["minecraft:bone_meal", "Focused Charm of the Tempest", "minecraft:tnt", "Explosive Gale Charm"],
                ["minecraft:bone_meal", "Sedated Charm of the Tempest", "minecraft:tnt", "Sedated Gale Charm"],

                # Quiver Storm -> Lockdown
                ["minecraft:blaze_rod", "Lesser Barrage Charm", "minecraft:ender_eye", "Lesser Charm of Precision"],
                ["minecraft:blaze_rod", "Greater Barrage Charm", "minecraft:ender_eye", "Greater Charm of Precision"],
                ["minecraft:blaze_rod", "Focused Barrage Charm", "minecraft:ender_eye", "Focused Charm of Precision"],
                ["minecraft:blaze_rod", "Swift Barrage Charm", "minecraft:ender_eye", "Swift Charm of Precision"],

                # Parting Shot -> Shrapnel Bomb
                ["minecraft:tripwire_hook", "Lesser Charm of Escape", "minecraft:flint", "Lesser Shattering Charm"],
                ["minecraft:tripwire_hook", "Hasty Charm of Escape", "minecraft:flint", "Swift Shattering Charm"],
                ["minecraft:tripwire_hook", "Sedated Charm of Escape", "minecraft:flint", "Heavy Shattering Charm"],
        ]:

            old_id, old_name, new_id, new_name = substitution

            if old_id not in self.replacements:
                self.replacements[old_id] = {}
            id_replacements = self.replacements[old_id]

            id_replacements[old_name] = (new_id, new_name)

    def process(self, item_meta, item):
        old_id = item_meta['id']
        old_name = item_meta['name']

        # This way around so always_equal works
        for replaceable_id in self.replacements:
            if replaceable_id == old_id:
                # This way around so always_equal works
                for replaceable_name in self.replacements[replaceable_id].keys():
                    if replaceable_name == old_name:
                        new_id, new_name = self.replacements[replaceable_id][replaceable_name]

                        item_meta['id'] = new_id
                        item_meta['name'] = new_name

        return False


class FixMasterworkLevels(SubstitutionRule):
    """Rule to correct invalid masterwork levels"""
    name = "Change the masterwork level of items"


    def __init__(self):
        super().__init__()
        self.replacements = {}

        for substitution in [
                # ["minecraft:example_item_id", "Example Name", "old masterwork level as text", "new masterwork level as text"],
                ["minecraft:wooden_sword", "Mycotoxicosis", "2", "3"],
        ]:

            old_id, old_name, old_masterwork, new_masterwork = substitution

            if old_id not in self.replacements:
                self.replacements[old_id] = {}
            id_replacements = self.replacements[old_id]

            if old_name not in id_replacements:
                id_replacements[old_name] = {}
            masterwork_replacements = id_replacements[old_name]

            masterwork_replacements[old_masterwork] = new_masterwork


    def process(self, item_meta, item):
        old_id = item_meta['id']
        old_name = item_meta['name']
        old_masterwork = item_meta['masterwork_level']

        # This way around so always_equal works
        for replaceable_id, id_replacements in self.replacements.items():
            if replaceable_id == old_id:
                # This way around so always_equal works
                for replaceable_name, masterwork_replacements in id_replacements.items():
                    if replaceable_name == old_name:
                        # This way around so always_equal works
                        for replacement_masterwork, new_masterwork in masterwork_replacements.items():
                            if replacement_masterwork == old_masterwork:
                                item_meta['masterwork_level'] = new_masterwork

        return False


################################################################################
# Substitution rules end

substitution_rules = SubstitutionRule.recursive_public_subclasses()
