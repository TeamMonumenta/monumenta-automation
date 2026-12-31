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

With --listen, commands come in over HTTP instead, until the process is stopped. The body of a POST to /
holds the commands, one per line, and the answer is their output once they have all finished. Its status is
200 if every command ran, 500 if one raised an error, and 403 if one was unknown or not allowed. A command
that ran may still say in its output that it couldn't do what was asked.
There is no login: anything that can reach the port can run what the console user has the rights to.

    curl --data "shard health" http://localhost:8080/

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
import sys
import time
import traceback

from aiohttp import web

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
    """Stands in for the Discord context that replies are sent to; replies go to standard output and are kept in lines"""
    def __init__(self):
        self._start = time.monotonic()
        self.lines = []
        self.channel = ConsoleChannel()
        self.author = ConsoleUser()

    async def send(self, content=None, *, file=None, files=None, **_):
        lines = [] if content is None else (str(content).splitlines() or [""])
        for attachment in ([file] if file is not None else []) + list(files or []):
            lines.append(f"(attached file: {_attachment_name(attachment)})")
        if not lines:
            return
        elapsed = int(time.monotonic() - self._start)
        stamp = f"[{elapsed // 3600:02}:{elapsed // 60 % 60:02}:{elapsed % 60:02}]"
        for line in lines:
            print(f"{stamp} {line}", flush=True)
            self.lines.append(line)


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


def create_instance(verbose):
    # Imported here so --help works without a bot config
    from automation_bot_instance import AutomationBotInstance

    instance = AutomationBotInstance(ConsoleBot(), {"msg_contents": None})
    if verbose:
        instance._debug = True
    return instance


async def run_commands(instance, ctx, commands, keep_going):
    from automation_bot_instance import config
    from lib_py3.lockout import LockoutException
    from lib_py3.lib_k8s import KubernetesWaitTimeout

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


async def run_console(commands, verbose, keep_going):
    return await run_commands(create_instance(verbose), ConsoleContext(), commands, keep_going)


async def send_heartbeats(instance):
    """Shards hold back messages from a sender until they get a heartbeat from it"""
    while True:
        try:
            await instance._socket.send_heartbeat_async()
        except Exception as ex:
            logging.warning("Failed to send rabbitmq heartbeat, will retry shortly: %r", ex)
        await asyncio.sleep(1)


async def listen(port, verbose):
    instance = create_instance(verbose)
    # The console runs one command at a time, also when two requests come in together
    lock = asyncio.Lock()

    async def handle_commands(request):
        commands = (await request.text()).splitlines()
        async with lock:
            ctx = ConsoleContext()
            result = await run_commands(instance, ctx, commands, keep_going=False)
        return web.Response(text="".join(f"{line}\n" for line in ctx.lines), status={OK: 200, FAILED: 500, REFUSED: 403}[result])

    async def handle_health(_):
        return web.Response(text="ok\n")

    app = web.Application()
    app.add_routes([web.post("/", handle_commands), web.get("/health", handle_health)])
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, port=port).start()
    print(f"Listening on port {port}", flush=True)

    if instance._socket is None:
        await asyncio.Event().wait()
    await send_heartbeats(instance)


def main():
    arg_parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arg_parser.add_argument("commands", nargs="*", help="commands to run in order; standard input if none")
    arg_parser.add_argument("--listen", type=int, metavar="PORT", help="take commands over HTTP on this port")
    arg_parser.add_argument("-v", "--verbose", action="store_true", help="show the commands the bot runs and their output, like ~verbose")
    args = arg_parser.parse_args()
    if args.listen is not None and args.commands:
        arg_parser.error("--listen takes its commands over HTTP")

    # The bot's own loggers are set to DEBUG, so the level has to be on the handler
    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO if args.verbose else logging.WARNING)
    logging.basicConfig(level=logging.DEBUG, handlers=[handler])

    interactive = not args.commands and args.listen is None and sys.stdin.isatty()
    commands = args.commands or _read_commands(interactive)

    try:
        if args.listen is not None:
            return asyncio.run(listen(args.listen, args.verbose))
        return asyncio.run(run_console(commands, args.verbose, keep_going=interactive))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
