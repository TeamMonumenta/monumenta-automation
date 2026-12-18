"""Player files, read and written as the weekly update's player phase does"""
import os

from quarry.types import nbt

from conftest import FIXTURE_PLAYER, FIXTURE_WORLD
from minecraft.player_dat_format.player import PlayerFile
from minecraft.world import World

PLAYER_ITEMS = 476


def fixture_player_path(world_path):
    return os.path.join(world_path, "playerdata", f"{FIXTURE_PLAYER}.dat")


def test_player_items():
    player = PlayerFile(fixture_player_path(FIXTURE_WORLD)).player
    assert player.nbt.at_path("DataVersion").value == 3700
    assert sum(1 for _ in player.recursive_iter_items()) == PLAYER_ITEMS


def test_save_without_changes_keeps_the_player(world_copy):
    path = fixture_player_path(world_copy)
    before = PlayerFile(path).player.nbt.deep_copy()
    PlayerFile(path).save()
    assert PlayerFile(path).player.nbt.equals_exact(before)


def test_item_change_is_saved(world_copy):
    path = fixture_player_path(world_copy)
    player_file = PlayerFile(path)
    for item in player_file.player.recursive_iter_items():
        item.nbt.value["smoke_test"] = nbt.TagByte(1)
    player_file.save()

    items = list(PlayerFile(path).player.recursive_iter_items())
    assert len(items) == PLAYER_ITEMS
    assert all(item.nbt.has_path("smoke_test") for item in items)


def test_enumerate_players():
    assert [os.path.basename(path) for path in World(FIXTURE_WORLD).enumerate_players()] == [f"{FIXTURE_PLAYER}.dat"]


def count_and_mark(player, marker):
    count = 0
    for item in player.recursive_iter_items():
        item.nbt.value[marker] = nbt.TagByte(1)
        count += 1
    return count


def fail(player):
    raise ValueError("on purpose")


def err_zero(_exception, _args):
    return 0


def test_parallel_iteration_saves(world_copy):
    # As weekly_update_player_data.py does: worker processes, results yielded back, players saved
    results = list(World(world_copy).iter_players_parallel(count_and_mark, err_zero, num_processes=2, autosave=True,
                                                         additional_args=("parallel_marker",)))
    assert results == [PLAYER_ITEMS]
    player = PlayerFile(fixture_player_path(world_copy)).player
    assert all(item.nbt.has_path("parallel_marker") for item in player.recursive_iter_items())


def test_parallel_iteration_reports_errors(world_copy):
    errors = []

    def record(exception, args):
        errors.append(exception)
        return -1

    # One process runs in this one, so the error function can record what it got
    assert list(World(world_copy).iter_players_parallel(fail, record, num_processes=1)) == [-1]
    assert len(errors) == 1 and isinstance(errors[0], ValueError)
