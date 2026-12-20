"""Tests for the automation bot's command argument parser (CommandArgumentParser in automation_bot_lib)"""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "discord_bots", "automation_bot"))
from automation_bot_lib import CommandArgumentError, CommandArgumentParser, comma_separated_ints  # noqa: E402


def weekly_update_parser():
    """The same arguments as the weekly update command"""
    parser = CommandArgumentParser("~weekly update")
    parser.add_argument("first", nargs="?", type=int, default=0, metavar="first phase")
    parser.add_argument("--last", type=int, default=math.inf, metavar="<phase>")
    parser.add_argument("--skip", type=comma_separated_ints, nargs="+", action="extend", default=[], metavar="<phase>")
    return parser


@pytest.mark.parametrize("text, first, last, skip", [
    ("", 0, math.inf, []),
    (" 5", 5, math.inf, []),
    (" 3 --last 11", 3, 11, []),
    (" --last 11 3", 3, 11, []),
    (" --skip 3,19 --skip 23", 0, math.inf, [3, 19, 23]),
    (" 4 --skip=7,", 4, math.inf, [7]),
    (" --skip 3 4", 0, math.inf, [3, 4]),
    (" 5 --skip 3 4,6 --last 20", 5, 20, [3, 4, 6]),
])
def test_parses(text, first, last, skip):
    args = weekly_update_parser().parse_text(text)
    assert (args.first, args.last, [number for value in args.skip for number in value]) == (first, last, skip)


@pytest.mark.parametrize("text, expected", [
    (" 4 5", "unrecognized arguments: 5"),
    (" --last", "expected one argument"),
    (" x", "invalid int value"),
    (" --bogus", "unrecognized arguments: --bogus"),
    (" --la 3", "unrecognized arguments: --la"),
    (" -h", "unrecognized arguments: -h"),
    (" --skip a,b", "expected comma-separated numbers"),
    (' "unclosed', "No closing quotation"),
])
def test_errors_raise_with_usage(text, expected):
    """Errors raise instead of exiting the process, and say how to use the command on one line"""
    with pytest.raises(CommandArgumentError) as info:
        weekly_update_parser().parse_text(text)
    message = str(info.value)
    assert expected in message
    usage = message.splitlines()[-1]
    assert usage.startswith("usage: ~weekly update ") and "[first phase]" in usage


def test_quoted_arguments_keep_spaces():
    parser = CommandArgumentParser("~test")
    parser.add_argument("words", nargs="*")
    assert parser.parse_text(' one "two three" \'four\'').words == ["one", "two three", "four"]
