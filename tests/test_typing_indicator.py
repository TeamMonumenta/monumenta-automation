"""Tests for the automation bot's typing indicator (automation_bot_lib.py)"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "discord_bots", "automation_bot"))
import automation_bot_lib  # noqa: E402
from automation_bot_lib import typing_indicator  # noqa: E402


class FakeContext:
    """Counts typing requests, each of which takes a while and may then fail"""
    def __init__(self, seconds=0, error=None):
        self.seconds = seconds
        self.error = error
        self.started = 0
        self.finished = 0

    async def typing(self):
        self.started += 1
        await asyncio.sleep(self.seconds)
        self.finished += 1
        if self.error:
            raise self.error


@pytest.fixture(autouse=True)
def short_times(monkeypatch):
    monkeypatch.setattr(automation_bot_lib, "TYPING_DELAY", 0.1)
    monkeypatch.setattr(automation_bot_lib, "TYPING_INTERVAL", 0.1)


def run(ctx, work_seconds, after_seconds=0.3):
    async def main():
        with typing_indicator(ctx):
            await asyncio.sleep(work_seconds)
        started = ctx.started
        await asyncio.sleep(after_seconds)
        assert ctx.started == started
        assert not automation_bot_lib._typing_tasks
    asyncio.run(main())


def test_quick_command_sends_nothing():
    ctx = FakeContext()
    run(ctx, 0)
    assert ctx.started == 0


@pytest.mark.parametrize("error", [None, OSError("connection reset"), RuntimeError("503")])
def test_repeats_until_done_even_if_it_fails(error):
    ctx = FakeContext(error=error)
    run(ctx, 0.55)
    assert ctx.started >= 2


def test_request_in_progress_is_not_cancelled():
    ctx = FakeContext(seconds=1)
    run(ctx, 0.5, after_seconds=1)
    assert ctx.started == ctx.finished == 1


def test_error_in_the_block_is_raised():
    async def main():
        with typing_indicator(FakeContext()):
            raise ValueError("from the command")
    with pytest.raises(ValueError):
        asyncio.run(main())
