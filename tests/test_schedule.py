"""Tests for the arguments and saved files of the automation bot's schedule command (schedule.py)"""
from datetime import datetime, timedelta, timezone
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "discord_bots", "automation_bot"))
from automation_bot_lib import CommandArgumentError  # noqa: E402
from schedule import (  # noqa: E402
    ScheduledAction, ScheduleStore, format_time_left, matching_shards, parse_duration, parse_schedule, unmatched_patterns,
)

NOW = datetime(2026, 12, 22, 14, 20, 30, tzinfo=timezone.utc)


def parse(text, action="restart"):
    return parse_schedule("~schedule", action, text, NOW)


def after(**kwargs):
    return int((NOW + timedelta(**kwargs)).timestamp())


@pytest.mark.parametrize("text, seconds", [
    ("15 minutes", 900), ("1 minute", 60), ("15m", 900), ("1 hour", 3600), ("2 hours", 7200), ("1h30m", 5400),
    ("1 Hour 30 Minutes", 5400), ("15", None), ("0 minutes", None), ("5 days", None), ("5 monkeys", None), ("", None),
])
def test_durations(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text, expected", [
    ("--at 21 --shards a", datetime(2026, 12, 22, 14, 21, tzinfo=timezone.utc)),
    # 14:20:00 has just passed
    ("--at 20 --shards a", datetime(2026, 12, 22, 15, 20, tzinfo=timezone.utc)),
    ("--at 0 --shards a", datetime(2026, 12, 22, 15, 0, tzinfo=timezone.utc)),
])
def test_at_minute_is_the_next_one(text, expected):
    assert parse(text)[0] == int(expected.timestamp())


@pytest.mark.parametrize("fmt", ["", ":F", ":R"])
def test_at_discord_timestamp(fmt):
    assert parse(f"--at <t:{after(days=1)}{fmt}> --shards a")[0] == after(days=1)


@pytest.mark.parametrize("text, patterns, reason", [
    ("--in 5 minutes --shards zenith* velocity-17", ["zenith*", "velocity-17"], "Maintenance"),
    ("--shards a,b, c --in 5 minutes", ["a", "b", "c"], "Maintenance"),
    ("--in 5 minutes --shards * --reason We're fixing --shards", ["*"], "We're fixing --shards"),
    ("--in 5 minutes --shards `*`\n--reason=\"Plugin   hotfix\"", ["*"], "Plugin hotfix"),
    ("--shards a --in 5 minutes --shards b", ["a", "b"], "Maintenance"),
    ("--in 5 minutes --shards a --reason `@everyone`", ["a"], "@everyone"),
])
def test_shards_and_reason(text, patterns, reason):
    assert parse(text) == (after(minutes=5), patterns, reason)


@pytest.mark.parametrize("text, expected", [
    ("--shards a", "one of the arguments --at --in is required"),
    ("--in 5 minutes", "required: --shards"),
    ("--in 5 minutes --shards ,", "expected at least one shard"),
    ("--in 5 minutes --at 5 --shards a", "not allowed with"),
    ("--in 5 --shards a", "expected a time such as"),
    ("--at 60 --shards a", "expected a minute"),
    ("--at \u0665 --shards a", "expected a minute"),
    ("--at <t:5> --shards a", "in the past"),
    ("--at <t:99999999999999999999> --shards a", "days away"),
    ("--in 5 minutes --shards a --reason", "expected a reason"),
])
def test_errors(text, expected):
    with pytest.raises(CommandArgumentError) as info:
        parse(text)
    assert expected in str(info.value)
    assert "usage: ~schedule restart " in str(info.value)


def test_maintenance_takes_no_shards():
    assert parse("--in 5 minutes --reason Soon", "maintenance") == (after(minutes=5), [], "Soon")
    with pytest.raises(CommandArgumentError):
        parse("--in 5 minutes --shards a", "maintenance")


def test_matching_shards():
    shards = {"zenith", "zenith-2", "velocity-17", "ring"}
    assert matching_shards(["zenith*", "zenith"], shards) == ["zenith", "zenith-2"]
    assert matching_shards(["*"], shards) == sorted(shards)
    assert unmatched_patterns(["zenith*", "rnig", "ring"], shards) == ["rnig"]


def test_format_time_left():
    assert [format_time_left(x) for x in (600, 60, 30, 1)] == ["10 minutes", "1 minute", "30 seconds", "1 second"]


def test_store(tmp_path):
    store = ScheduleStore(tmp_path / "schedule")
    assert store.load() == ([], [])

    def scheduled(time):
        result = ScheduledAction(store.next_id(), "restart", time, ["*"], "Caf\u00e9", "someone", 5, 6, ["ring"])
        store.save(result)
        return result

    late, soon = scheduled(200), scheduled(100)
    (tmp_path / "schedule" / "3.json").write_text("{")
    actions, errors = store.load()
    assert actions == [soon, late]
    assert [path.name for path, _ in errors] == ["3.json"]
    assert store.next_id() == 4
    store.delete(late.id)
    store.delete(late.id)
    assert store.next_id() == late.id
