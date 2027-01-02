#!/usr/bin/env python3
"""Runs automation bot commands from a terminal instead of Discord

Commands are written the way they would be in Discord, with or without the prefix:

    automation_bot_console.py "stop and backup" "weekly update 9"

With no commands given, they are read from standard input, one per line; blank lines and lines
starting with # are skipped. From a terminal there is a prompt, and the session goes on after a
command fails.

Commands run in order, and the first one that fails stops the rest. A command fails when it isn't
a command of this bot, the console has no rights to it, or it raises an error. Many commands report
problems as a message and return instead of raising (weekly update finding a shard still running,
for one), and those don't stop the commands after them, so read the output before relying on a
run of several commands.

The console waits for anything it scheduled with the schedule command before it exits.

Exit status: 0 if every command ran, 1 if a command raised an error, 2 if a command was unknown or
not allowed.

Files the bot would attach in Discord are not sent anywhere; their paths are printed instead.

The bot is set up from the same config as the Discord bot (BOT_CONFIG or ~/.monumenta_bot/config.yml).
The console is a Discord user with id 0 in channel 0, so its rights come from the config's
permissions like anyone else's. config_overrides in the auth file replaces top-level values of the
config, such as permissions with the console added:

    config_overrides:
        permissions:
            users:
                0: {"name": "console", "rights": ["@root"]}
            groups_by_role: {}
            groups:
                "@root": ["+*"]
"""

import argparse
import asyncio
import logging
import re
import sys
import time
import traceback

# Exit statuses
OK = 0
FAILED = 1
REFUSED = 2


class ConsoleUser():
    """Stands in for the Discord user who sent a message"""
    id = 0
    name = "console"
    display_name = "console"
    mention = "@console"
    roles = ()
    bot = False


class ConsoleChannel():
    """Stands in for the Discord channel a message was sent in"""
    id = 0
    name = "console"
    members = ()


class ConsoleMessage():
    """Stands in for a Discord message"""
    def __init__(self, content):
        self.id = 0
        self.content = content
        self.author = ConsoleUser()
        self.channel = ConsoleChannel()
        self.attachments = []
        self.reactions = []


def _attachment_name(attachment):
    """The path of a discord.File made from a path, or else the name it would have in Discord"""
    path = getattr(getattr(attachment, "fp", None), "name", None)
    if isinstance(path, str):
        return path
    return getattr(attachment, "filename", None) or str(attachment)


class ConsoleContext():
    """Stands in for the Discord context that replies are sent to; replies go to standard output"""
    def __init__(self):
        self._start = time.monotonic()
        self.channel = ConsoleChannel()
        self.author = ConsoleUser()

    async def send(self, content=None, *, file=None, files=None, **_):
        # Discord shows <t:...> as a time in the reader's time zone
        content = None if content is None else re.sub(r"<t:(\d+)(:\w)?>", lambda match: time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(int(match[1]))), str(content))
        lines = [] if content is None else (content.splitlines() or [""])
        for attachment in ([file] if file is not None else []) + list(files or []):
            lines.append(f"(attached file: {_attachment_name(attachment)})")
        if not lines:
            return
        elapsed = int(time.monotonic() - self._start)
        stamp = f"[{elapsed // 3600:02}:{elapsed // 60 % 60:02}:{elapsed % 60:02}]"
        for line in lines:
            print(f"{stamp} {line}", flush=True)


class ConsoleBot():
    """Stands in for the Discord bot; there are no channels to find"""
    user = None

    def get_channel(self, _):
        return None


def _read_commands(interactive):
    """Commands from standard input, with a prompt when it is a terminal"""
    if not interactive:
        yield from sys.stdin
        return
    while True:
        try:
            yield input("bot> ")
        except EOFError:
            print()
            return


async def run_commands(commands, verbose, keep_going):
    # Imported here so --help works without a bot config
    from automation_bot_instance import AutomationBotInstance, config
    from lib_py3.lockout import LockoutException
    from lib_py3.lib_k8s import KubernetesWaitTimeout

    instance = AutomationBotInstance(ConsoleBot(), {"msg_contents": None})
    if verbose:
        instance._debug = True
    ctx = ConsoleContext()

    status = OK
    commands = iter(commands)
    # Read in a thread, so that waiting for input doesn't hold up a countdown
    while (command := await asyncio.to_thread(next, commands, None)) is not None:
        command = command.strip()
        if not command or command.startswith("#"):
            continue
        if not command.startswith(config.PREFIX):
            command = config.PREFIX + command
        await ctx.send(f"> {command}")

        # Found the way handle_message finds it, which does nothing for a command it can't run
        text = command[len(config.PREFIX):]
        matches = [name for name in instance._all_commands if text.startswith(name)]
        match = max(matches, key=len) if matches else None
        if match is None:
            await ctx.send(f"Not a bot command: {command}")
            result = REFUSED
        elif match not in instance._commands:
            await ctx.send(f"`{match}` is not enabled on this bot ({config.NAME})")
            result = REFUSED
        elif not instance.check_permissions(match, ConsoleUser()):
            await ctx.send(f"The console user has no rights to `{match}`")
            result = REFUSED
        else:
            result = OK
            try:
                await instance.handle_message(ctx, ConsoleMessage(command))
            except LockoutException:
                await ctx.send("There is a lockout preventing that action")
                result = FAILED
            except KubernetesWaitTimeout as ex:
                # The message says what each shard is stuck on; the traceback adds nothing
                await ctx.send(str(ex))
                result = FAILED
            except Exception:
                await ctx.send(traceback.format_exc())
                result = FAILED
            if result != OK:
                await ctx.send(f"Failed: {command}")

        if result != OK:
            status = result
            if not keep_going:
                break
    await instance.wait_for_scheduled()
    return status


def main():
    arg_parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arg_parser.add_argument("commands", nargs="*", help="commands to run in order; standard input if none")
    arg_parser.add_argument("-v", "--verbose", action="store_true", help="show the commands the bot runs and their output, like ~verbose")
    args = arg_parser.parse_args()

    # The bot's own loggers are set to DEBUG, so the level has to be on the handler
    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO if args.verbose else logging.WARNING)
    logging.basicConfig(level=logging.DEBUG, handlers=[handler])

    interactive = not args.commands and sys.stdin.isatty()
    commands = args.commands or _read_commands(interactive)

    try:
        return asyncio.run(run_commands(commands, args.verbose, keep_going=interactive))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
