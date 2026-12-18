"""Small helpers from lib_py3.common that much of the code relies on"""
import uuid

from quarry.types import nbt

from lib_py3.common import get_entity_uuid, uuid_to_mc_uuid_tag_int_array


def test_uuid_int_array_round_trip():
    for _ in range(1000):
        original = uuid.uuid4()
        entity = nbt.TagCompound({"UUID": uuid_to_mc_uuid_tag_int_array(original)})
        assert get_entity_uuid(entity) == original


def test_uuid_int_array_known_value():
    # As Minecraft stores 00000000-0000-0001-ffff-ffff00000002
    tag = uuid_to_mc_uuid_tag_int_array(uuid.UUID("00000000-0000-0001-ffff-ffff00000002"))
    assert tag.to_mojangson() == "[I;0,1,-1,2]"
