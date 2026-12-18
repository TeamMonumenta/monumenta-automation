"""NBT as the update tools use it: Mojangson in and out, and binary round trips"""
import pytest
from quarry.types import nbt

ITEMS = [
    r'''{xaoeu:"aoeu"}''',
    # Lore with escaped quotes, enchantments, attribute modifiers with longs and doubles
    r'''{display:{Lore:['{"text":"§9Cloth Armor"}','{"text":"§8King\'s Valley : §6Patron Made"}','{"text":"§1§oA cobalt blue shift"}'],color:37355,Name:"{\"text\":\"§3§lCobaltean Cape\"}"},Enchantments:[{lvl:2s,id:"minecraft:feather_falling"},{lvl:1s,id:"minecraft:mending"}],AttributeModifiers:[{UUIDMost:-6264657341144218168L,UUIDLeast:-8082316997105348303L,Amount:1.5d,Slot:"chest",AttributeName:"generic.armor",Operation:0,Name:"Modifier"}]}''',
    # The same with spaces
    r'''{display: {Lore: ['{"text":"§9Cloth Armor"}', '{"text":"§8King\'s Valley : §6Patron Made"}'], color: 37355, Name: "{\"text\":\"§3§lCobaltean Cape\"}"}, Enchantments: [{lvl: 1s, id: "minecraft:protection"}], Damage: 0}''',
    # Int arrays
    r'''{display:{Name:"{\"text\":\"§5§lSignal Flare - Party Rocket\"}"},Fireworks:{Flight:1b,Explosions:[{Type:2b,Colors:[I;16711680],FadeColors:[I;16738063]},{Type:2b,Colors:[I;526591],FadeColors:[I;15138563]}]}}''',
    # Single-quoted strings holding JSON
    r'''{display:{Name:'{"text":"§2§lNecronomicon"}',Lore:['{"text":"§8Monumenta : §6Patron Made"}','{"text":"§r"}']}}''',
    # Escaped unicode inside JSON text
    r'''{display:{Lore:["{\"text\":\"\\u00a78Celsian Isles : \\u00a75Unique\"}"],Name:"{\"text\":\"§e§lBewitched Firework\"}"},Enchantments:[{lvl:1s,id:"minecraft:flame"}]}''',
    # Other number types, empty containers, byte and long arrays
    r'''{f:1.5f,d:-2.25d,l:9007199254740993L,s:-3s,b:1b,empty_list:[],empty_compound:{},ba:[B;1b,2b],la:[L;1L,-1L]}''',
]


@pytest.mark.parametrize("text", ITEMS)
def test_mojangson_round_trip(text):
    tag = nbt.TagCompound.from_mojangson(text)
    again = nbt.TagCompound.from_mojangson(tag.to_mojangson())
    assert again == tag
    assert again.equals_exact(tag)


@pytest.mark.parametrize("text", ITEMS)
def test_binary_round_trip(text):
    root = nbt.TagRoot({"": nbt.TagCompound.from_mojangson(text)})
    assert nbt.TagRoot.from_bytes(root.to_bytes()) == root


@pytest.mark.parametrize("text", ["x", "{xaoeu", "{xaoeu:w"])
def test_mojangson_rejects_bad_input(text):
    with pytest.raises(Exception):
        nbt.TagCompound.from_mojangson(text)


def test_character_outside_the_bmp_is_written_as_java_does():
    # Java's modified UTF-8 writes U+1F30A as the surrogate pair D83C DF0A
    assert nbt.TagString("\U0001f30a").to_bytes() == b"\x00\x06\xed\xa0\xbc\xed\xbc\x8a"
    assert nbt.TagString.from_bytes(b"\x00\x06\xed\xa0\xbc\xed\xbc\x8a").value == "\U0001f30a"


def test_deep_copy_is_independent():
    tag = nbt.TagCompound.from_mojangson(ITEMS[1])
    copy = tag.deep_copy()
    copy.at_path("display").value["color"] = nbt.TagInt(1)
    assert tag.at_path("display.color").value == 37355
