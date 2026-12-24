# -*- coding: utf-8 -*-
"""What the schedule command does that needs neither Discord nor the servers: reading its arguments, choosing shards, and saving"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
import json
from pathlib import Path
import re

from automation_bot_lib import CommandArgumentParser

# Players are told, and the tab list shows it, from this long before
NOTICE_SECONDS = 60 * 60

# Seconds left at which players on the affected shards are told
COUNTDOWN = [60 * minutes for minutes in (50, 40, 30, 20, 10, 7, 5, 3, 2, 1)] + [30, 15, 10, 5, 4, 3, 2, 1]

# The countdown in Discord stops here. Messages closer together than this run into its rate limit
DISCORD_COUNTDOWN_END = 30

# Mostly to catch mistyped timestamps
MAX_DAYS = 30

RE_TIMESTAMP = re.compile(r"<t:(-?\d+)(?::[a-zA-Z])?>")
RE_DURATION_PART = re.compile(r"(\d+)\s*(hours?|hrs?|h|minutes?|mins?|m)(?![a-z])\s*")
RE_REASON = re.compile(r"(?:^|\s)--reason(?:=|\s+|$)(.*)", flags=re.DOTALL)


class ScheduleError(Exception):
    """Parts of a scheduled action failed. The message says which"""


@dataclass
class ScheduledAction:
    """Something the bot will do at a set time"""
    id: int
    # stop, restart or maintenance
    action: str
    # Unix timestamp
    time: int
    # As they were typed, so * and zenith* include shards started in the meantime. Empty for maintenance
    patterns: list
    reason: str
    author_name: str
    author_id: int
    channel_id: int
    # The shards that matched when this was scheduled. Heartbeats are how the bot knows about other hosts' shards,
    # and it may not have received any yet if it has only just started
    shards: list = field(default_factory=list)

    @property
    def seconds_left(self):
        return self.time - datetime.now(timezone.utc).timestamp()

    @property
    def summary(self):
        """What will be done, for Discord. Backticks keep * from being formatting, and a reason from mentioning anyone"""
        what = "maintenance mode" if self.action == "maintenance" else f"{self.action} `{' '.join(self.patterns)}`"
        return f"{what} (`{self.reason}`)"


def parse_duration(text):
    """Seconds in a duration such as 15 minutes, 1h30m or 1 hour 30 minutes; None if it isn't one"""
    text = text.strip().lower()
    seconds = 0
    position = 0
    while position < len(text):
        part = RE_DURATION_PART.match(text, position)
        if part is None:
            return None
        seconds += int(part[1]) * (3600 if part[2].startswith("h") else 60)
        position = part.end()
    return seconds or None


def parse_at(text, now):
    """Unix timestamp for a Discord timestamp, or for the next time the clock is at a minute past the hour; None if it is neither"""
    timestamp = RE_TIMESTAMP.fullmatch(text)
    if timestamp:
        return int(timestamp[1])
    if not re.fullmatch(r"[0-9]{1,2}", text) or int(text) > 59:
        return None
    result = now.replace(minute=int(text), second=0, microsecond=0)
    if result < now:
        result += timedelta(hours=1)
    return int(result.timestamp())


def parse_schedule(prog, action, text, now):
    """Reads the arguments after `schedule <action>`, returning (unix timestamp, shard patterns, reason)

    Raises CommandArgumentError, saying what is wrong and how to use the command.
    """
    parser = CommandArgumentParser(f"{prog} {action}")
    when = parser.add_mutually_exclusive_group(required=True)
    when.add_argument("--at", metavar="<minute or Discord timestamp>")
    when.add_argument("--in", dest="duration", nargs="+", metavar="<number> <hours|minutes>")
    if action != "maintenance":
        parser.add_argument("--shards", nargs="+", action="extend", required=True, metavar="<shard>")
    # Only here for the usage line
    parser.add_argument("--reason", metavar="<reason, up to the end of the message>")

    # The reason is taken as it was typed, as an apostrophe would be an unclosed quote to the parser
    reason = "Maintenance"
    reason_match = RE_REASON.search(text)
    if reason_match:
        text = text[:reason_match.start()]
        reason = " ".join(reason_match[1].replace("`", "'").split())
        if len(reason) > 1 and reason[0] == reason[-1] and reason[0] in "'\"":
            reason = reason[1:-1]
        if not reason:
            parser.error("argument --reason: expected a reason")

    args = parser.parse_text(text)

    if args.duration is not None:
        duration = parse_duration(" ".join(args.duration))
        if duration is None:
            parser.error("argument --in: expected a time such as 15 minutes or 1h30m")
        time = int(now.timestamp()) + duration
    else:
        time = parse_at(args.at, now)
        if time is None:
            parser.error("argument --at: expected a minute from 0 to 59 or a Discord timestamp")
    if time < int(now.timestamp()):
        parser.error("that time is in the past")
    if time > now.timestamp() + MAX_DAYS * 24 * 60 * 60:
        parser.error(f"that time is more than {MAX_DAYS} days away")

    patterns = []
    if action != "maintenance":
        patterns = [name for value in args.shards for name in value.replace("`", "").split(",") if name]
        if not patterns:
            parser.error("argument --shards: expected at least one shard")
    return time, patterns, reason


def matching_shards(patterns, shards):
    """The shards that match any of the patterns, sorted"""
    return sorted(shard for shard in shards if any(fnmatchcase(shard, pattern) for pattern in patterns))


def unmatched_patterns(patterns, shards):
    """The patterns that match none of the shards"""
    return [pattern for pattern in patterns if not matching_shards([pattern], shards)]


def is_proxy(shard):
    return shard.startswith(("velocity", "bungee"))


def format_time_left(seconds):
    """Such as 1 minute or 30 seconds"""
    number, unit = (seconds // 60, "minute") if seconds >= 60 else (seconds, "second")
    return f"{number} {unit}{'' if number == 1 else 's'}"


class ScheduleStore():
    """Keeps scheduled actions in a folder, one file each, so they outlive the bot"""

    def __init__(self, folder):
        self._folder = Path(folder)

    def _path(self, action_id):
        return self._folder / f"{action_id}.json"

    def save(self, scheduled):
        self._folder.mkdir(mode=0o775, parents=True, exist_ok=True)
        # Renamed into place, so that a bot killed while writing doesn't leave half a file
        temporary = self._folder / f"{scheduled.id}.tmp"
        temporary.write_text(json.dumps(asdict(scheduled), ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self._path(scheduled.id))

    def delete(self, action_id):
        self._path(action_id).unlink(missing_ok=True)

    def next_id(self):
        """The lowest number that isn't in use, counting files that can't be read"""
        result = 1
        while self._path(result).exists():
            result += 1
        return result

    def load(self):
        """Returns the saved actions, soonest first, and a list of (path, error) for files that couldn't be read"""
        actions = []
        errors = []
        for path in self._folder.glob("*.json"):
            try:
                actions.append(ScheduledAction(**json.loads(path.read_text(encoding="utf-8"))))
            except Exception as ex:
                errors.append((path, ex))
        return sorted(actions, key=lambda scheduled: scheduled.time), errors
