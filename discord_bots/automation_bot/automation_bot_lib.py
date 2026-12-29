# -*- coding: utf-8 -*-

import argparse
import contextlib
import datetime
import asyncio
import logging
#import traceback
import subprocess
import os
import shlex
import sys

logger = logging.getLogger(__name__)

################################################################################
# Typing indicator

# Quick commands finish before this and never show the indicator
TYPING_DELAY = 2
# Discord shows the indicator for 10 seconds each time
TYPING_INTERVAL = 8

# Keeps the tasks from being garbage collected while they run
_typing_tasks = set()


@contextlib.contextmanager
def typing_indicator(ctx):
    """Shows the bot as typing in ctx's channel until the block ends. Problems with Discord never affect the block

    Don't use discord.py's own "async with ctx.typing()" around real work. It waits for Discord before running the block, and
    raises if that fails, so the work never starts. It also cancels its request at the end. If that request was waiting for a
    global rate limit, discord.py never notices that the limit is over, and the bot can't send anything until it restarts.
    """
    done = asyncio.Event()

    async def keep_typing():
        delay = TYPING_DELAY
        while True:
            try:
                await asyncio.wait_for(done.wait(), delay)
                return
            except asyncio.TimeoutError:
                delay = TYPING_INTERVAL
            try:
                await ctx.typing()
            except Exception as ex:
                logger.debug("Failed to send a typing indicator: %r", ex)

    task = asyncio.create_task(keep_typing())
    _typing_tasks.add(task)
    task.add_done_callback(_typing_tasks.discard)
    try:
        yield
    finally:
        # Don't cancel the task, see above
        done.set()


################################################################################
# Command arguments

class CommandArgumentError(Exception):
    """A bot command's arguments couldn't be parsed. The message says what was wrong and how to use the command"""


class CommandArgumentParser(argparse.ArgumentParser):
    """argparse for the arguments of a bot command

    The text after the command is split the way a shell would split it, so an argument can hold spaces if it is quoted.
    argparse's own error handling prints to stderr and exits the process, which would take the whole bot down,
    so every error raises CommandArgumentError instead, with argparse's message and the usage line.
    There is no -h/--help: the command's docstring, shown by the help command, says how to use it.
    """

    def __init__(self, prog, **kwargs):
        # The usage line goes to Discord, so it isn't wrapped to a terminal's width
        kwargs.setdefault("formatter_class", lambda prog: argparse.HelpFormatter(prog, width=1000))
        super().__init__(prog=prog, add_help=False, allow_abbrev=False, **kwargs)

    def parse_text(self, text):
        """Parses the text after the command name"""
        try:
            words = shlex.split(text)
        except ValueError as ex:
            self.error(str(ex))
        return self.parse_args(words)

    def error(self, message):
        raise CommandArgumentError(f"{message}\n{self.format_usage().strip()}")

    def exit(self, status=0, message=None):
        self.error(message.strip() if message else "invalid arguments")


def comma_separated_ints(text):
    """argparse type for a comma-separated list of integers, such as 3,5,19"""
    try:
        return [int(x) for x in text.split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected comma-separated numbers, got {text!r}")


################################################################################
# Utility Functions

def get_list_match(item, lst):
    tmpitem = item.lower()

    match = None
    for x in lst:
        if x.lower().startswith(tmpitem):
            if x.lower() == tmpitem:
                # Exact match - return it
                return x
            elif match is None:
                # Partial match - keep track of it
                match = x
            else:
                # Multiple matches - don't want to return the wrong one!
                return None
    return match

def datestr():
    return datetime.datetime.now().strftime("%Y_%m_%d")

def escape_triple_backtick(text):
    return text.replace('```', '` ` `')

def split_string(text):
    # Maximum number of characters in a single line
    n = 1950

    splits = text.splitlines()
    result = []
    cur = None
    for i in splits:
        while True:
            if cur is None and len(i) <= n:
                cur = i;
                break # Done with i
            elif cur is None and len(i) > n:
                # Annoying case - one uber long line. Have to split into chunks
                result = result + [i[:n]]
                i = i[n:]
                pass # Repeat this iteration
            elif len(cur) + len(i) < n:
                cur = cur + "\n" + i
                break # Done with i
            else:
                result = result + [cur]
                cur = None
                pass # Repeat this iteration

    if cur is not None:
        result = result + [cur]
        cur = None

    return result

def get_available_storage(path = '.'):
    size_data = os.statvfs(path)
    block_size = size_data.f_frsize
    blocks_available = size_data.f_bavail
    return block_size * blocks_available
