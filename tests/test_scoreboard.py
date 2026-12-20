"""scoreboard.dat files: read, change in bulk, save"""
from quarry.types import nbt

from lib_py3.scoreboard import Scoreboard


def make_scoreboard(path, scores):
    player_scores = [nbt.TagCompound({
        "Name": nbt.TagString(name),
        "Objective": nbt.TagString(objective),
        "Score": nbt.TagInt(score),
        "Locked": nbt.TagByte(0),
    }) for name, objective, score in scores]
    root = nbt.TagRoot({"": nbt.TagCompound({
        "DataVersion": nbt.TagInt(3700),
        "data": nbt.TagCompound({
            "Objectives": nbt.TagList([]),
            "PlayerScores": nbt.TagList(player_scores),
        }),
    })})
    nbt.NBTFile(root).save(str(path))
    return str(path)


def test_set_add_and_save(tmp_path):
    path = make_scoreboard(tmp_path / "scoreboard.dat", [("alice", "D1Access", 1), ("bob", "D1Access", 0)])
    scoreboard = Scoreboard(path)
    scoreboard.set_score("bob", "D1Finished", 7)
    scoreboard.add_score("alice", "D1Access", 1000)
    scoreboard.add_score("carol", "D1Access", 5)
    scoreboard.save()

    again = Scoreboard(path)
    assert again.get_score("alice", "D1Access") == 1001
    assert again.get_score("bob", "D1Finished") == 7
    assert again.get_score("carol", "D1Access") == 5
    assert again.get_score("nobody", "D1Access", Fallback=-1) == -1


def test_batch_score_changes(tmp_path):
    path = make_scoreboard(tmp_path / "scoreboard.dat",
                           [("alice", "D1Access", 1), ("bob", "D1Access", 0), ("carol", "D1Access", 1500), ("carol", "D1Finished", 1)])
    scoreboard = Scoreboard(path)
    scoreboard.batch_score_changes([
        {"condition": {"Objective": "D1Access", "Score": {"min": 1}},
         "actions": {"add": [{"Objective": "D1Access", "Score": 1000}]}},
        {"condition": {"Objective": "D1Access", "Score": {"min": 2000}},
         "actions": {"set": [{"Objective": "D1Access", "Score": 0}, {"Objective": "D1Finished", "Score": 0}]}},
    ])
    assert scoreboard.get_score("alice", "D1Access") == 1001
    assert scoreboard.get_score("bob", "D1Access") == 0
    assert scoreboard.get_score("carol", "D1Access") == 0
    assert scoreboard.get_score("carol", "D1Finished") == 0


def test_search_scores_applies_every_condition(tmp_path):
    path = make_scoreboard(tmp_path / "scoreboard.dat",
                           [("alice", "D1Access", 1), ("alice", "D1Finished", 5), ("bob", "D1Access", 0)])
    scoreboard = Scoreboard(path)

    def found(**conditions):
        return sorted((score.at_path("Name").value, score.at_path("Objective").value) for score in scoreboard.search_scores(**conditions))

    assert found(Name="alice") == [("alice", "D1Access"), ("alice", "D1Finished")]
    assert found(Objective="D1Access") == [("alice", "D1Access"), ("bob", "D1Access")]
    assert found(Objective="D1Access", Score={"min": 1}) == [("alice", "D1Access")]
    assert found(Score={"not_in": [0, 1]}) == [("alice", "D1Finished")]


def test_reset_scores_removes_only_matching_scores(tmp_path):
    path = make_scoreboard(tmp_path / "scoreboard.dat",
                           [("alice", "D1Access", 1), ("alice", "D1Finished", 5), ("bob", "D1Access", 0)])
    scoreboard = Scoreboard(path)
    scoreboard.reset_scores(Objective="D1Access")
    scoreboard.save()

    again = Scoreboard(path)
    assert again.get_score("alice", "D1Access") is None
    assert again.get_score("bob", "D1Access") is None
    assert again.get_score("alice", "D1Finished") == 5

    again.reset_scores(Name="alice")
    assert again.get_score("alice", "D1Finished") is None
