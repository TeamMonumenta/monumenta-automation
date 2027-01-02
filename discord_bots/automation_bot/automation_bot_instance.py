# -*- coding: utf-8 -*-

import asyncio
import contextlib
import contextvars
from email.utils import parsedate_to_datetime
import json
import logging
import math
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from pprint import pformat
from urllib.parse import urlparse

import aiohttp
import discord
import feedparser
import git
import redis
import yaml
from discord.ext import commands

logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

# TODO: This is ugly and needs updating if we ever move this file
_file_depth = 3
_file = os.path.abspath(__file__)
_top_level = os.path.abspath(os.path.join(_file, '../'*_file_depth))

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../utility_code"))
from lib_py3.zfs_snapshot_manager import ZFSSnapshotManager
from lib_py3.common import decode_escapes, get_discord_timestamp, int_to_ordinal
from lib_py3.lockout import LockoutAPI, LockoutException
from lib_py3.raffle import vote_raffle
from lib_py3.lib_k8s import KubernetesManager
from lib_py3.lib_sockets import SocketManager
from lib_py3.shard_health import ShardHealth
from lib_py3.shard_status import ShardStatusTracker
from lib_py3.redis_scoreboard import RedisRBoard
from minecraft.world import World

from config import Config
from automation_bot_lib import CommandArgumentError, CommandArgumentParser, comma_separated_ints, datestr, escape_triple_backtick, split_string
from schedule import (
    COUNTDOWN, DISCORD_COUNTDOWN_END, NOTICE_SECONDS, ScheduledAction, ScheduleError, ScheduleStore,
    format_time_left, is_proxy, matching_shards, parse_schedule, unmatched_patterns,
)

config = Config()

# The directory the current command runs in, see cd()
_working_dir: contextvars.ContextVar[str] = contextvars.ContextVar("working_dir", default=os.getcwd())

# The data repo contains plenty of files with CRLF line endings, and 'git add' warns about
# every single one of them ("CRLF will be replaced by LF the next time Git touches it").
# core.safecrlf=false only silences those warnings - it doesn't change how git stores files,
# and any other warnings/errors from git are still displayed.
GIT_ADD_ALL = 'git -c core.safecrlf=false add .'

class Listening():
    """Class to keep track of whether a bot is listening to a user or not"""
    def __init__(self):
        self._set = set()

    def isListening(self, key):
        """Checks listening state"""
        logger.debug("Listening _set: %s", pformat(self._set))
        logger.debug("Listening key: %s", pformat(key))
        if not isinstance(key, tuple):
            key = (key.channel.id, key.author.id)
        return key not in self._set

    def select(self, key):
        """Listen on"""
        if not isinstance(key, tuple):
            key = (key.channel.id, key.author.id)
        self._set.remove(key)

    def deselect(self, key):
        """Listen off"""
        if not isinstance(key, tuple):
            key = (key.channel.id, key.author.id)
        self._set.add(key)

    def set(self, key, value):
        """Set listen state"""
        if value:
            self.select(key)
        else:
            self.deselect(key)

    def toggle(self, key):
        """Negate current listen state"""
        if not isinstance(key, tuple):
            key = (key.channel.id, key.author.id)
        if self.isListening(key):
            self.deselect(key)
        else:
            self.select(key)

class AutomationBotInstance(commands.Cog):
    """Instance of an automation bot per channel"""

    ################################################################################
    # Entry points

    def __init__(self, bot: commands.Bot, rreact: dict):
        self._bot = bot

        # For raffle reactions
        self._rreact = rreact

        # Tasks started by delete_in_background(), kept so they aren't garbage collected while running
        self._background_deletes = set()

        self._always_listening_commands = [
            "list bots",
            "select",
        ]

        # All actions - these are reduced down by the actions configured for this bot
        self._commands = {
            "help": self.action_help,
            "list bots": self.action_list_bots,
            "select": self.action_select_bot,
            "batch": self.action_batch,
            "update avatar": self.action_update_avatar,

            "verbose": self.action_verbose,
            "test": self.action_test,
            "testpriv": self.action_test_priv,
            "testunpriv": self.action_test_unpriv,

            "lockout": self.action_lockout,
            "lockout check *": self.action_lockout_check_all,
            "lockout check": self.action_lockout_check,
            "lockout clear": self.action_lockout_clear,
            "lockout claim": self.action_lockout_claim,

            "list shards": self.action_list_shards,
            "instances": self.action_list_instances,
            "start": self.action_start,
            "stop": self.action_stop,
            "restart": self.action_restart,

            "view scores": self.action_view_scores,
            "get score": self.action_get_player_scores,
            "set score": self.action_set_player_scores,

            "badname": self.action_bad_name,
            "market ban": self.action_market_ban,
            "player find": self.action_player_find,
            "player rollback": self.action_player_rollback,
            "player content": self.action_player_content,
            "player content transfer": self.action_player_content,
            "player shard": self.action_player_shard,
            "player shard transfer": self.action_player_shard,
            "player account transfer": self.action_player_account_transfer,
            "player transfer": self.action_player_transfer,
            "player wipe": self.action_player_wipe,

            "update item": self.action_update_items,
            "gen server config": self.action_gen_server_config,
            "run replacements": self.action_run_replacements,
            "find loot problems": self.action_find_loot_problems,
            "get commands": self.action_get_commands,
            "list world loot": self.action_list_world_loot,

            "generate instances": self.action_generate_instances,
            "prepare update bundle": self.action_prepare_update_bundle,
            "prepare stage bundle": self.action_prepare_stage_bundle,
            "apply stage bundle": self.action_apply_stage_bundle,
            "fetch update bundle": self.action_fetch_update_bundle,
            "schedule": self.action_schedule,
            "stop and backup": self.action_stop_and_backup,
            "weekly update": self.action_weekly_update,
            "get raffle seed": self.action_get_raffle_seed,
            "run test raffle": self.action_run_test_raffle,

            "stage": self.action_stage,
            "generate demo release": self.action_gen_demo_release,
            "broadcastcommand": self.action_dummy,
            "broadcastcommand deop": self.action_dummy,
            "broadcastcommand op": self.action_dummy,
            "broadcastbungeecommand": self.action_dummy,
            "broadcastminecraftcommand": self.action_dummy,
            "broadcastproxycommand": self.action_dummy,
            "deop": self.action_dummy,
            "op": self.action_dummy,
            "sendcommand": self.action_dummy,
            "shard health": self.action_dummy,
            "profile": self.action_dummy,
            "heapdump": self.action_dummy,

            "get timestamp": self.action_get_timestamp,
            "remind": self.action_remind,
            "remind me": self.action_remind,
        }
        self._all_commands = set(self._commands.keys())

        self._dungeons = {
            "blue": "InstanceBlue",
            "brown": "InstanceBrown",
            "corridors": "InstanceCorridors",
            "cyan": "InstanceCyan",
            "depths": "InstanceDepths",
            "forum": "InstanceForum",
            "fortune": "InstanceFortune",
            "gallery": "InstanceGallery",
            "gray": "InstanceGray",
            "hexfall": "InstanceHexfall",
            "indigo": "InstanceIndigo",
            "labs": "InstanceLabs",
            "lightblue": "InstanceLightBlue",
            "lightgray": "InstanceLightGray",
            "lime": "InstanceLime",
            "magenta": "InstanceMagenta",
            "orange": "InstanceOrange",
            "pink": "InstancePink",
            "purple": "InstancePurple",
            "reverie": "InstanceReverie",
            "rush": "InstanceRush",
            "shiftingcity": "InstanceShifting",
            "skt": "InstanceSKT",
            "teal": "InstanceTeal",
            "tutorial": "InstanceTutorial",
            "white": "InstanceWhite",
            "willows": "InstanceWillows",
            "yellow": "InstanceYellow",
            "zenith": "InstanceZenith",
        }

        self._status_messages = {
            "Shard Status": self._get_list_shards_str_status,
            "Server Time": self._time_summary,
            "Public Events": self._gameplay_event_summary,
        }
        if config.K8S_NAMESPACE != "play":
            self._status_messages["Developer Lockouts"] = self._get_lockout_message
        if config.STAGE_SOURCE:
            self._status_messages["Last `~stage` Sync"] = self._get_last_stage_sync_message

        self._gameplay_events = {}

        self._zfs_snapshot_manager = None
        if config.ZFS_SNAPSHOT_MANAGER_CONFIG is not None:
            self._zfs_snapshot_manager = ZFSSnapshotManager(config.ZFS_SNAPSHOT_MANAGER_CONFIG["host"], config.ZFS_SNAPSHOT_MANAGER_CONFIG["port"])

        # Reference to the post update backup task, kept so it isn't garbage collected while running
        self._post_update_backup_task = None

        try:
            self._name = config.NAME
            self._shards = config.SHARDS
            self._server_dir = config.SERVER_DIR

            self._persistence_path = Path(f'/home/epic/4_SHARED/bot_persistence/{self._name}')
            self._persistence_path.mkdir(mode=0o775, parents=True, exist_ok=True)

            # Running schedule commands, as id: (ScheduledAction, task)
            self._scheduled = {}
            self._schedule_store = ScheduleStore(self._persistence_path / 'schedule')
            # Messages about them still to be sent, and what keeps those in order
            self._schedule_posts = set()
            self._schedule_post_lock = asyncio.Lock()

            self._status_channel = None
            if config.STATUS_CHANNEL:
                try:
                    self._status_channel = self._bot.get_channel(config.STATUS_CHANNEL)
                    logging.info("Found status channel: %s", config.STATUS_CHANNEL)
                except Exception:
                    logging.error("Cannot connect to status channel: %s", config.STATUS_CHANNEL)

            self._event_alerts_channel = None
            if config.EVENT_ALERTS_CHANNEL:
                try:
                    self._event_alerts_channel = self._bot.get_channel(config.EVENT_ALERTS_CHANNEL)
                    logging.info("Found event alerts channel: %s", config.EVENT_ALERTS_CHANNEL)
                except Exception:
                    logging.error("Cannot connect to event alerts channel: %s", config.EVENT_ALERTS_CHANNEL)

            self._socket = None
            if config.RABBITMQ:
                try:
                    conf = config.RABBITMQ

                    # Get the event loop on the main thread
                    loop = asyncio.get_event_loop()

                    def send_message_to_channel(message, channel):
                        # TODO: This is sort of cheating - channel isn't really a context, but it does have a .send()...
                        # Probably hard to fix though
                        logger.debug('Attempting to send %s to %s', message, channel.name)
                        asyncio.run_coroutine_threadsafe(self.display_verbatim(channel, message), loop)

                    def socket_callback(message):
                        message_channel = message.get("channel", None)
                        if not message_channel:
                            return

                        if message_channel == "monumentanetworkrelay.heartbeat":
                            return

                        try:
                            #logger.info("Got socket message: %s", pformat(message))
                            if self._audit_channel:
                                if message_channel == "Monumenta.Automation.AuditLog":
                                    # Schedule the display coroutine back on the main event loop
                                    send_message_to_channel(message["data"]["message"], self._audit_channel)

                            if self._admin_channel:
                                if message_channel == "Monumenta.Automation.AdminNotification":
                                    send_message_to_channel(message["data"]["message"], self._admin_channel)

                            if self._audit_severe_channel:
                                if message_channel == "Monumenta.Automation.AuditLogSevere":
                                    send_message_to_channel(message["data"]["message"], self._audit_severe_channel)

                            if self._chat_mod_audit_channel:
                                if message_channel == "Monumenta.Automation.ChatModAuditLog":
                                    send_message_to_channel(message["data"]["message"], self._chat_mod_audit_channel)

                            if self._death_audit_channel:
                                if message_channel == "Monumenta.Automation.DeathAuditLog":
                                    send_message_to_channel(message["data"]["message"], self._death_audit_channel)

                            if self._player_audit_channel:
                                if message_channel == "Monumenta.Automation.PlayerAuditLog":
                                    send_message_to_channel(message["data"]["message"], self._player_audit_channel)

                            if self._mail_audit_channel:
                                if message_channel == "Monumenta.Automation.MailAuditLog":
                                    send_message_to_channel(message["data"]["message"], self._mail_audit_channel)

                            if self._mod_mail_audit_channel:
                                if message_channel == "Monumenta.Automation.ModMailAuditLog":
                                    send_message_to_channel(message["data"]["message"], self._mod_mail_audit_channel)

                            if self._market_audit_channel:
                                if message_channel == "Monumenta.Automation.MarketAuditLog":
                                    send_message_to_channel(message["data"]["message"], self._market_audit_channel)

                            if self._report_audit_channel:
                                if message_channel == "Monumenta.Automation.ReportAuditLog":
                                    send_message_to_channel(message["data"]["message"], self._report_audit_channel)

                            if self._stage_notify_channel:
                                if message_channel == "Monumenta.Automation.stage":
                                    # Schedule the display coroutine back on the main event loop
                                    # TODO: This is sort of cheating - channel isn't really a context, but it does have a .send()...
                                    # Probably hard to fix though
                                    asyncio.run_coroutine_threadsafe(self.stage_data_request(self._stage_notify_channel, message["data"]), loop)

                            if self._status_channel or self._event_alerts_channel:
                                if message_channel == "monumenta.eventbroadcast.update":
                                    event_data = message.get("data", None)
                                    if event_data is None:
                                        return

                                    event_shard = event_data.get("shard", None)
                                    event_id = event_data.get("eventName", None)
                                    event_time_left = event_data.get("timeLeft", None)

                                    if not all([
                                            isinstance(event_shard, str),
                                            isinstance(event_id, str),
                                            isinstance(event_time_left, int),
                                    ]):
                                        return

                                    event_map = self._gameplay_events.get(event_id, None)
                                    if event_map is None:
                                        event_map = {}
                                        self._gameplay_events[event_id] = event_map

                                    if event_time_left < 0:
                                        if event_shard in event_map:
                                            del event_map[event_shard]
                                        if len(event_map) == 0:
                                            del self._gameplay_events[event_id]
                                        return

                                    now = datetime.utcnow()
                                    gameplay_event = event_map.get(event_shard, None)
                                    is_new_event = False
                                    if gameplay_event is None:
                                        is_new_event = True
                                        gameplay_event = {
                                            "shard": event_shard,
                                            "event_id": event_id,
                                        }
                                        event_map[event_shard] = gameplay_event
                                    gameplay_event["last_update"] = now
                                    if event_time_left > 0:
                                        gameplay_event["ETA"] = now + timedelta(seconds=event_time_left)
                                        if is_new_event:
                                            asyncio.run_coroutine_threadsafe(self.handle_new_event(gameplay_event), loop)
                                    else:
                                        gameplay_event.pop("ETA", False)
                        except Exception:
                            logger.warning("Error handling message: %s", json.dumps(
                                message,
                                ensure_ascii=False,
                                indent=2,
                                separators=(',', ': ')
                            ))
                            logger.warning(traceback.format_exc())

                    log_level = conf.get("log_level", 20)
                    self._socket = SocketManager(conf["host"], conf["name"], durable=conf["durable"], callback=(socket_callback if conf["process_messages"] else None), log_level=log_level, track_heartbeats=(conf.get("track_heartbeats", False)), track_remote_players=(conf.get("track_heartbeats", False)))

                    # Add commands that require the sockets here!
                    self._commands["broadcastcommand"] = self.action_broadcastcommand
                    self._commands["broadcastcommand deop"] = self.action_broadcastcommand
                    self._commands["broadcastcommand op"] = self.action_broadcastcommand
                    self._commands["broadcastbungeecommand"] = self.action_broadcastbungeecommand
                    self._commands["broadcastminecraftcommand"] = self.action_broadcastminecraftcommand
                    self._commands["broadcastproxycommand"] = self.action_broadcastproxycommand
                    self._commands["deop"] = self.action_deop
                    self._commands["op"] = self.action_op
                    self._commands["sendcommand"] = self.action_sendcommand
                    self._commands["shard health"] = self.action_shard_health
                    self._commands["profile"] = self.action_profile
                    self._commands["heapdump"] = self.action_heapdump
                    self._all_commands = set(self._commands.keys())

                    self._audit_channel = None
                    if "audit_channel" in conf:
                        try:
                            self._audit_channel = self._bot.get_channel(conf["audit_channel"])
                            logging.info("Found audit channel: %s", conf["audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to audit channel: %s", conf["audit_channel"])
                    self._audit_severe_channel = None
                    if "audit_severe_channel" in conf:
                        try:
                            self._audit_severe_channel = self._bot.get_channel(conf["audit_severe_channel"])
                            logging.info("Found audit severe channel: %s", conf["audit_severe_channel"])
                        except Exception:
                            logging.error("Cannot connect to audit severe channel: %s", conf["audit_severe_channel"])
                    self._chat_mod_audit_channel = None
                    if "chat_mod_audit_channel" in conf:
                        try:
                            self._chat_mod_audit_channel = self._bot.get_channel(conf["chat_mod_audit_channel"])
                            logging.info("Found mail audit channel: %s", conf["chat_mod_audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to mail audit channel: %s", conf["chat_mod_audit_channel"])
                    self._death_audit_channel = None
                    if "death_audit_channel" in conf:
                        try:
                            self._death_audit_channel = self._bot.get_channel(conf["death_audit_channel"])
                            logging.info("Found death audit channel: %s", conf["death_audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to death audit channel: %s", conf["death_audit_channel"])
                    self._player_audit_channel = None
                    if "player_audit_channel" in conf:
                        try:
                            self._player_audit_channel = self._bot.get_channel(conf["player_audit_channel"])
                            logging.info("Found player audit channel: %s", conf["player_audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to player audit channel: %s", conf["player_audit_channel"])
                    self._mail_audit_channel = None
                    if "mail_audit_channel" in conf:
                        try:
                            self._mail_audit_channel = self._bot.get_channel(conf["mail_audit_channel"])
                            logging.info("Found mail audit channel: %s", conf["mail_audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to mail audit channel: %s", conf["mail_audit_channel"])
                    self._mod_mail_audit_channel = None
                    if "mod_mail_audit_channel" in conf:
                        try:
                            self._mod_mail_audit_channel = self._bot.get_channel(conf["mod_mail_audit_channel"])
                            logging.info("Found mod mail audit channel: %s", conf["mod_mail_audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to mod mail audit channel: %s", conf["mod_mail_audit_channel"])
                    self._market_audit_channel = None
                    if "market_audit_channel" in conf:
                        try:
                            self._market_audit_channel = self._bot.get_channel(conf["market_audit_channel"])
                            logging.info("Found market audit channel: %s", conf["market_audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to market audit channel: %s", conf["market_audit_channel"])
                    self._report_audit_channel = None
                    if "report_audit_channel" in conf:
                        try:
                            self._report_audit_channel = self._bot.get_channel(conf["report_audit_channel"])
                            logging.info("Found report audit channel: %s", conf["report_audit_channel"])
                        except Exception:
                            logging.error("Cannot connect to report audit channel: %s", conf["report_audit_channel"])
                    self._admin_channel = None
                    if "admin_channel" in conf:
                        try:
                            self._admin_channel = self._bot.get_channel(conf["admin_channel"])
                            logging.info("Found admin channel: %s", conf["admin_channel"])
                        except Exception:
                            logging.error("Cannot connect to admin channel: %s", conf["admin_channel"])

                    self._stage_notify_channel = None
                    if "stage_notify_channel" in conf:
                        try:
                            self._stage_notify_channel = self._bot.get_channel(conf["stage_notify_channel"])
                            logging.info("Found stage notify channel: %s", conf["stage_notify_channel"])
                        except Exception:
                            logging.error("Cannot connect to stage notify channel channel: %s", conf["stage_notify_channel"])
                except Exception as e:
                    logger.warning('Failed to connect to rabbitmq: %s', e)

            # Remove any commands that aren't available in the config
            for command in set(self._commands.keys()):
                if command not in config.COMMANDS:
                    self._commands.pop(command)

            for command in config.COMMANDS:
                if command not in self._commands:
                    logger.warning("Command %s specified in config but does not exist", command)

            self._permissions = config.PERMISSIONS
            self._debug = False
            self._listening = Listening()
            self._k8s = KubernetesManager(config.K8S_NAMESPACE)
            self._shard_status = ShardStatusTracker(self._k8s, self._persistence_path / 'shard_states', self._socket)
        except KeyError as e:
            sys.exit(f'Config missing key: {e}')

    async def handle_message(self, ctx: discord.ext.commands.Context, message):
        """Called by parent bot on receiving a message"""

        msg = message.content

        if not msg.strip().startswith(config.PREFIX):
            return

        match = None
        for command in self._all_commands:
            if msg[1:].startswith(command):
                if match is None or len(match) < len(command):
                    match = command
        if match is None:
            return

        if match not in self._always_listening_commands and not self._listening.isListening(message):
            return

        if match not in self._commands:
            return

        if self.check_permissions(match, message.author):
            await self._commands[match](ctx, match, message)
        else:
            await self.send_with_retry(ctx, "Sorry " + message.author.mention + ", you do not have permission to run this command")

    async def load_raffle_reaction(self):
        """Loads persistent raffle reaction ID"""
        await self.clear_raffle_reaction(save=False)

        raffle_path = self._persistence_path / 'raffle.json'
        if not raffle_path.is_file():
            return

        raffle_data = json.loads(raffle_path.read_text(encoding='utf-8-sig'))
        reaction_data = raffle_data.get("reaction", {})

        channel_id = reaction_data.get("channel_id", None)

        if channel_id is None:
            return
        try:
            channel = self._bot.get_channel(channel_id)
        except Exception:
            return

        message_id = reaction_data.get("message_id", None)
        if message_id is None:
            return
        try:
            msg = await channel.fetch_message(message_id)
        except discord.errors.NotFound:
            return

        await self.update_raffle_reaction(channel, msg, save=False)

    async def clear_raffle_reaction(self, channel_id=None, message_id=None, save=True):
        """Clears the currently set raffle message"""
        if channel_id is not None and message_id is not None:
            if not (channel_id == self._rreact.get("channel_id", None) and message_id == self._rreact.get("message_id", None)):
                return

        if self._rreact.get("msg", None) is not None:
            try:
                await self._rreact["msg"].remove_reaction('\U0001f441', self._bot.user)
            except Exception:
                try:
                    channel = self._bot.get_channel(channel_id)
                except Exception:
                    return

                self._bot.rlogger.warning("Failed to remove previous reaction in %s", channel.name if channel is not None else channel_id)
                self._bot.rlogger.warning(traceback.format_exc())

        self._rreact.update({
            "timestamp": datetime.now().timestamp(),
            "channel_id": None,
            "message_id": None,
            "msg_contents": None,
            "count": 0,
            "msg": None,
        })
        if save:
            self.save_raffle_reaction()

    async def update_raffle_reaction(self, channel, msg, save=True):
        """Attempt to update the current raffle message"""
        highest_reaction_count = 0
        self._bot.rlogger.debug("Reactions: %s", msg.reactions)
        for reaction in msg.reactions:
            reaction_name = reaction.emoji
            if isinstance(reaction_name, (discord.Emoji, discord.PartialEmoji)):
                reaction_name = reaction_name.name

            if '\U0001f441' in reaction_name:
                continue

            highest_reaction_count = max(highest_reaction_count, reaction.count)

        if channel.id == self._rreact.get("channel_id", None) and msg.id == self._rreact.get("message_id", None):
            if highest_reaction_count == 0:
                await self.clear_raffle_reaction(save=save)
                return

            self._rreact["count"] = highest_reaction_count
            if save:
                self.save_raffle_reaction()
            return

        msg_contents = re.sub("''*", "'", msg.clean_content).replace('\\', '').replace('```', '` ` `')
        if len(msg_contents) < 1:
            return

        # Conditionally timezone aware cutoff time
        if msg.created_at.tzinfo is None:
            time_cutoff = datetime.utcnow() - timedelta(days=7)
        else:
            time_cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        self._bot.rlogger.debug("time_cutoff=%s      msg.created_at=%s", time_cutoff, msg.created_at)

        if msg.created_at <= time_cutoff:
            return
        self._bot.rlogger.debug("Reaction was new enough")

        if not (
                highest_reaction_count > self._rreact["count"]
                or time_cutoff.timestamp() > self._rreact["timestamp"]
        ):
            return

        # If the bot can't react to a message due to permission issues, don't mark it as the winning message
        try:
            await msg.add_reaction('\U0001f441')
        except Exception:
            self._bot.rlogger.warning("Permission denied adding reaction in channel %s", channel.name)
            return

        if self._rreact["msg"] is not None:
            try:
                await self._rreact["msg"].remove_reaction('\U0001f441', self._bot.user)
            except Exception:
                self._bot.rlogger.warning("Failed to remove previous reaction in %s", channel.name)
                self._bot.rlogger.warning(traceback.format_exc())

        self._rreact.update({
            "timestamp": msg.created_at.timestamp(),
            "channel_id": channel.id,
            "message_id": msg.id,
            "msg_contents": msg_contents,
            "count": highest_reaction_count,
            "msg": msg,
        })
        if save:
            self.save_raffle_reaction()

    def save_raffle_reaction(self):
        """Saves the raffle message to persistent storage"""
        raffle_path = self._persistence_path / 'raffle.json'

        raffle_data = {
            "reaction": {
                "channel_id": self._rreact.get("channel_id", None),
                "message_id": self._rreact.get("message_id", None),
            },
        }

        with open(raffle_path, 'w', encoding='utf-8') as fp:
            print(
                json.dumps(
                    raffle_data,
                    ensure_ascii=False,
                    indent=2,
                    separators=(',', ': ')
                ),
                file=fp
            )


    def get_event_details(self, event_id):
        """Gets details about an event (like bosses)"""
        details_path = self._persistence_path / 'event_details' / f'{event_id}.json'
        if not details_path.is_file():
            return {
                "display_name": f'{event_id} (no event details file)'
            }
        try:
            return json.loads(details_path.read_text(encoding='utf-8-sig'))
        except Exception as ex:
            logger.warning(f'Failed to load event details - {ex}:')
            logger.warning(traceback.format_exc())
            return {
                "display_name": f'{event_id} (error loading event details)'
            }


    async def status_tick(self):
        """Updates bot status message(s) if required and possible"""

        if self._status_channel is None:
            return

        status_path = self._persistence_path / 'status.json'
        status_data = {
            "messages": {}
        }
        if status_path.is_file():
            status_data = json.loads(status_path.read_text(encoding='utf-8-sig'))
        messages = status_data["messages"]

        for header, callback in self._status_messages.items():
            try:
                new_message = await callback()
            except Exception as ex:
                new_message = f'```\n{ex}\n{traceback.format_exc()}\n```'

            previous_status = messages.get(header, None)
            message_id = None
            previous_timestamp = 0
            previous_message = None
            if previous_status is not None:
                message_id = previous_status["message_id"]
                previous_timestamp = previous_status.get("modify_time", 0)
                previous_message = previous_status["message_data"]

            now = datetime.utcnow()
            now_timestamp = now.timestamp()
            always_update_seconds = 15 * 60
            if (
                    new_message == previous_message
                    and now_timestamp // always_update_seconds == previous_timestamp // always_update_seconds
            ):
                continue

            msg = None
            if message_id is not None:
                try:
                    msg = await self._status_channel.fetch_message(message_id)
                except discord.errors.NotFound:
                    msg = None

            modify_time = "Last updated " + get_discord_timestamp(now, ":R")
            formatted_message = f'**{header}** {modify_time}\n{new_message}'
            if len(formatted_message) >= 2000:
                formatted_message = f'**{header}** {modify_time}\nStatus message character limit exceeded; please wait...'
            if msg is None:
                msg = await self._status_channel.send(formatted_message)
                message_id = msg.id
            else:
                await msg.edit(content=formatted_message)

            messages[header] = {
                "message_id": message_id,
                "modify_time": now_timestamp,
                "message_data": new_message,
            }

        with open(status_path, 'w', encoding='utf-8') as fp:
            print(
                json.dumps(
                    status_data,
                    ensure_ascii=False,
                    indent=2,
                    separators=(',', ': ')
                ),
                file=fp
            )


    async def handle_new_event(self, gameplay_event):
        if self._event_alerts_channel is None:
            return

        shard = gameplay_event.get("shard", "UNKNOWN")
        event_id = gameplay_event.get("event_id", "UNKNOWN")
        eta = gameplay_event.get("ETA", None)
        threshold = datetime.utcnow() + timedelta(minutes=2)
        if eta is None or eta < threshold:
            return

        event_details = self.get_event_details(event_id)
        display_name = event_details.get("display_name", f'{event_id} (no display name provided)')
        role_id = event_details.get("role", None)

        role_mention = ''
        if role_id is not None:
            role = self._event_alerts_channel.guild.get_role(role_id)
            if role:
                role_mention = f' {role.mention}'

        formatted_message = f'{display_name} is starting on {shard} {get_discord_timestamp(eta, ":R")}{role_mention}'
        await self._event_alerts_channel.send(formatted_message)


    async def host_rss_tick(self):
        if self._admin_channel is None:
            return

        config_path = self._persistence_path / 'host_server_notices.json'
        if not config_path.is_file():
            return

        previous_alerts_path = self._persistence_path / 'previous_host_server_notices.json'
        previous_alerts = set()
        if previous_alerts_path.is_file():
            previous_alerts_json = json.loads(previous_alerts_path.read_text(encoding='utf-8-sig'))
            previous_alerts.update(previous_alerts_json["previous"])

        config = json.loads(config_path.read_text(encoding='utf-8-sig'))
        role_id = config["role"]
        keywords = config["keywords"]
        urls = config["urls"]

        role = self._admin_channel.guild.get_role(role_id)

        status_alerts = []
        current_alerts = set()
        for rss_url, rss_description in urls.items():
            rss = None
            async with aiohttp.ClientSession(loop=asyncio.get_event_loop()) as session:
                async with asyncio.timeout(10):
                    async with session.get(rss_url) as response:
                        rss = feedparser.parse(await response.text())
            if rss is None:
                return

            for entry in rss.entries:
                entry_time = parsedate_to_datetime(entry.published).timestamp()

                title = entry.title
                link = entry.link
                description = entry.description
                searchable_text = f'{title} {description}'

                matching_keywords = []
                for keyword, keyword_description in keywords.items():
                    if keyword in searchable_text:
                        matching_keywords.append(keyword_description)

                if not matching_keywords:
                    continue

                affected_str = ', '.join(sorted(matching_keywords))
                alert_message = f'<t:{int(entry_time)}:F> (<t:{int(entry_time)}:R>) {affected_str} mentioned in [{rss_description}]({link})'
                status_alerts.append((entry_time, alert_message))
                current_alerts.add(alert_message)

        new_alerts = current_alerts - previous_alerts

        if new_alerts:
            displayed_lines = []
            for _, alert in sorted(status_alerts):
                displayed_lines.append(alert)
            if role:
                displayed_lines.append(role.mention)

            await self._admin_channel.send('\n'.join(displayed_lines))

        if current_alerts != previous_alerts:
            with open(previous_alerts_path, 'w', encoding='utf-8') as fp:
                print(
                    json.dumps(
                        {"previous": list(current_alerts)},
                        ensure_ascii=False,
                        indent=2,
                        separators=(',', ': ')
                    ),
                    file=fp
                )
        

    # Entry points
    ################################################################################

    ################################################################################
    # Infrastructure

    def check_permissions(self, command: str, author):
        """Checks that an author has permission to run a command"""
        logger.debug("author.id = %s", author.id)
        user_info = self._permissions["users"].get(author.id, {"rights":["@everyone"]})
        logger.debug("User info = %s", pformat(user_info))
        # This is a copy, not a reference
        user_rights = list(user_info.get("rights", ["@everyone"]))
        for role in author.roles:
            permGroupName = self._permissions["groups_by_role"].get(role.id, None)
            if permGroupName is not None:
                user_rights = [permGroupName] + user_rights

        return self.check_permissions_explicitly(command, user_rights)

    def check_permissions_explicitly(self, command: str, user_rights):
        """
        Unlike check_permissions, this does not get assigned to an object.
        It checks exactly that the user_rights provided can run the command.
        """
        result = False
        already_checked = set()
        while len(user_rights) > 0:
            perm = user_rights.pop(0)
            if perm[0] == "@":
                # Permission group
                if perm not in already_checked:
                    already_checked.add(perm)
                    user_rights = self._permissions["groups"][perm] + user_rights
                continue
            givenPerm = perm[0] == "+"
            if (perm[1:] == command or perm[1:] == "*"):
                result = givenPerm

        return result

    @staticmethod
    async def send_with_retry(
        ctx: discord.ext.commands.Context,
        content=None, *, tts=False, embed=None, embeds=None, file=None, files=None, stickers=None,
        delete_after=None, nonce=None, allowed_mentions=None, reference=None,
        mention_author=None, view=None, suppress_embeds=False, silent=False, poll=None
    ):
        """Sends a message, retrying for 10 minutes if Discord has trouble or can't be reached"""
        if nonce is None:
            # Discord ignores a message with the same nonce as a recent one, so a retry doesn't post twice.
            # discord.py would pick a new nonce for each try.
            nonce = secrets.randbits(64)
        tz = timezone.utc
        abort_timestamp = datetime.now(tz) + timedelta(minutes=10)
        attempts = 1
        while True:
            try:
                await ctx.send(
                    content=content, tts=tts, embed=embed, embeds=embeds, file=file, files=files, stickers=stickers,
                    delete_after=delete_after, nonce=nonce, allowed_mentions=allowed_mentions, reference=reference,
                    mention_author=mention_author, view=view, suppress_embeds=suppress_embeds, silent=silent, poll=poll
                )
                return
            except (discord.errors.DiscordServerError, aiohttp.ClientError, OSError):
                # discord.py closes the files after the first try, so they can't be sent again
                if file or files or datetime.now(tz) >= abort_timestamp:
                    raise
                await asyncio.sleep(min(60, 5 * attempts))
                attempts += 1

    async def display_verbatim(self, ctx: discord.ext.commands.Context, text: str, text_format=""):
        """Respond with verbatim text split into chunks that fit the message size"""
        for chunk in split_string(escape_triple_backtick(text)):
            await self.send_with_retry(ctx, "```" + text_format + "\n" + chunk + "\n```")

    async def debug(self, ctx: discord.ext.commands.Context, text: str):
        """Log debug text to the console, and if verbose mode is on, respond with it also"""
        logger.debug(text)
        if self._debug:
            for chunk in split_string(text):
                await self.send_with_retry(ctx, chunk)

    async def cd(self, ctx: discord.ext.commands.Context, path: str):
        """Changes the directory that the rest of this command runs its shell commands in

        discord.py handles each message in its own asyncio task, and each task has its own copy of a ContextVar. Since each command
        starts from a different message, each task can be given its own virtual working directory attached to that ContextVar.

        The bot's actual working directory never changes. run() now changes each run command's working directory. 
        NOTE: because the bot doesn't actually change directories, it can't use relative paths directly outside of run() after cd()
        """
        await self.debug(ctx, "Changing path to `" + path + "`")
        new_dir = os.path.normpath(os.path.join(_working_dir.get(), path))
        if not os.path.isdir(new_dir):
            raise NotADirectoryError(f"Not a directory: {new_dir}")
        _working_dir.set(new_dir)

    async def display(self, ctx: discord.ext.commands.Context, msg: str):
        """Respond with text split into chunks that fit the message size"""
        for chunk in split_string(msg):
            await self.send_with_retry(ctx, chunk)

    async def _read_stream(self, queue, stream, process_line, terminator):
        """Reads a stream of text, such as from a pipe, and passes it into a queue one line at a time.

        When a new line is ready, `process_line(line)` is run to handle any formatting or class-wrapping that is required

        When all lines have been read, adds the specified terminator to the queue to mark the stream as done.
        """
        loop = asyncio.get_event_loop()
        while True:
            line = await stream.readline()
            if line:
                asyncio.run_coroutine_threadsafe(queue.put(process_line(line)), loop)
            else:
                asyncio.run_coroutine_threadsafe(queue.put(terminator), loop)
                break

    async def run(self, ctx: discord.ext.commands.Context, cmd, ret=0, displayOutput=False, suppressStdErr=False, streamOutput=False):
        """Run a shell command"""
        # TODO HERE:
        '''
        https://stackoverflow.com/questions/2996887/how-to-replicate-tee-behavior-in-python-when-using-subprocess
        https://kevinmccarthy.org/2016/07/25/streaming-subprocess-stdin-and-stdout-with-asyncio-in-python/
        https://docs.python.org/3.10/library/asyncio-subprocess.html?ref=kevinmccarthy.org#examples
        https://docs.python.org/3/library/asyncio-dev.html#concurrency-and-multithreading
        '''
        if not isinstance(cmd, list):
            # For simple stuff, splitting on spaces is enough
            splitCmd = cmd.split(' ')
        else:
            # For complicated stuff, the caller must split appropriately
            splitCmd = cmd
        await self.debug(ctx, "Executing:\n```\n" + escape_triple_backtick(str(splitCmd)) + "\n```")
        process = await asyncio.create_subprocess_exec(*splitCmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=_working_dir.get())
        stdout, stderr = await process.communicate()
        rc = process.returncode

        await self.debug(ctx, f"Result: {rc}")

        stdout = stdout.decode('utf-8')
        if stdout:
            await self.debug(ctx, f"stdout from command `{cmd}`:")
            logger.debug(stdout)

            if self._debug or displayOutput:
                await self.display_verbatim(ctx, stdout)

        stderr = stderr.decode('utf-8')
        if stderr and not suppressStdErr:
            await self.send_with_retry(ctx, f"stderr from command `{cmd}`:")
            await self.display_verbatim(ctx, stderr)

        if isinstance(ret, int) and rc != ret:
            raise ValueError(f"Expected result {ret}, got result {rc} while processing `{cmd!r}`")

        if isinstance(ret, (list, tuple, set)) and rc not in ret:
            raise ValueError(f"Expected result in {ret}, got result {rc} while processing `{cmd!r}`")

        return stdout

    async def fast_copy(self, ctx: discord.ext.commands.Context, src, dst):
        """Copies a file or folder to dst. If dst ends with a slash, the copy goes inside that folder and keeps its name"""
        if dst.endswith("/"):
            dst += os.path.basename(src.rstrip("/"))

        # dst may not exist yet, but the folder it goes in does. A missing src is reported by the copy itself
        filesystems = await self.run(ctx, ["stat", "-f", "-c", "%T", src, os.path.dirname(dst) or "."], ret=(0, 1), suppressStdErr=True)
        if "nfs" in filesystems.split():
            # Between servers, cp takes 3 times as long as rsync on small files, and a bit longer on large ones
            full_src = os.path.join(_working_dir.get(), src)
            if os.path.isdir(full_src) and not os.path.islink(full_src):
                # Without a slash, rsync would make another folder inside dst
                src = src.rstrip("/") + "/"
            await self.run(ctx, ["rsync", "-a", src, dst])
        else:
            # On ZFS, cp makes the copy share the original's blocks (block cloning), so hardly any data is read or written.
            # rsync can't do that and takes several times as long on worlds.
            # -T is for when dst is a folder that already exists. Without it, cp would make another folder inside dst
            await self.run(ctx, ["cp", "-afT", src, dst])

    async def fast_delete(self, ctx: discord.ext.commands.Context, doomed):
        """Deletes a file or folder, if it exists"""
        # cd() only changes the directory that run() uses, so a relative path has to be resolved before python looks at it
        # With a slash at the end, a link to a folder would count as the folder, and what it points to would be deleted
        doomed = os.path.join(_working_dir.get(), doomed).rstrip("/")
        if os.path.isdir(doomed) and not os.path.islink(doomed):
            # Syncing from an empty folder deletes everything inside, but keeps the folder itself
            with tempfile.TemporaryDirectory() as empty:
                await self.run(ctx, ["rsync", "-r", "--delete", f"{empty}/", f"{doomed}/"])
            await self.run(ctx, ["rmdir", doomed])
        else:
            await self.run(ctx, ["rm", "-f", doomed])

    async def stop(self, ctx: discord.ext.commands.Context, shards, wait=True, owner=None, wait_heartbeat=False):
        """Stop shards"""
        if not isinstance(shards, list):
            shards = [shards,]

        lockout_owner = owner if owner is not None else self._name
        for shard in shards:
            opt_lockout = await self.check_lockout(ctx, lockout_owner, shard)
            if opt_lockout:
                raise opt_lockout.as_discord_exception()

        await self.debug(ctx, f"Stopping shards [{','.join(shards)}]...")
        await self._k8s.stop(shards, wait=wait)
        await self.debug(ctx, f"Stopped shards [{','.join(shards)}]")

    async def start(self, ctx: discord.ext.commands.Context, shards, wait=True, owner=None, wait_heartbeat=False):
        """Start shards"""
        if not isinstance(shards, list):
            shards = [shards,]

        lockout_owner = owner if owner is not None else self._name
        for shard in shards:
            opt_lockout = await self.check_lockout(ctx, lockout_owner, shard)
            if opt_lockout:
                raise opt_lockout.as_discord_exception()

        await self.debug(ctx, f"Starting shards [{','.join(shards)}]...")
        k8_task = asyncio.create_task(self._k8s.start(shards, wait=wait))

        heartbeat_waiting_set = set(shards) - config.HEARTBEAT_FREE_SHARDS
        if (
            wait and wait_heartbeat and heartbeat_waiting_set and
            self._socket is not None and config.RABBITMQ and config.RABBITMQ.get("track_heartbeats", False)
        ):
            try:
                async with asyncio.timeout(300):
                    while heartbeat_waiting_set - set(self._socket.remote_heartbeats()):
                        await asyncio.sleep(1)
                        if k8_task.done() and k8_task.exception():
                            # Kubernetes gave up (say, no room to schedule a shard); no heartbeat is coming
                            await k8_task  # Re-raise exception
            except TimeoutError:
                if k8_task:
                    await k8_task

                still_waiting = heartbeat_waiting_set - set(self._socket.remote_heartbeats())
                started_shards = []
                for shard in shards:
                    if shard not in still_waiting:
                        started_shards.append(shard)

                lines = []
                if still_waiting:
                    lines.append(f"Timed out waiting for shards [{','.join(sorted(still_waiting))}]")
                if started_shards:
                    lines.append(f"Started shards [{','.join(started_shards)}]")
                await self.display(ctx, "\n".join(lines))
                raise

        if k8_task:
            await k8_task

        await self.debug(ctx, f"Started shards [{','.join(shards)}]")

    async def restart(self, ctx: discord.ext.commands.Context, shards, wait=True, owner=None, wait_heartbeat=False):
        """Restart shards"""
        if not isinstance(shards, list):
            shards = [shards,]

        lockout_owner = owner if owner is not None else self._name
        for shard in shards:
            opt_lockout = await self.check_lockout(ctx, lockout_owner, shard)
            if opt_lockout:
                raise opt_lockout.as_discord_exception()

        await self.debug(ctx, f"Restarting shards [{','.join(shards)}]...")
        k8_task = asyncio.create_task(self._k8s.restart(shards, wait=wait))

        heartbeat_waiting_set = set(shards) - config.HEARTBEAT_FREE_SHARDS
        if (
            wait and wait_heartbeat and heartbeat_waiting_set and
            self._socket is not None and config.RABBITMQ and config.RABBITMQ.get("track_heartbeats", False)
        ):
            await self.debug(ctx, f"Restarting shards: waiting for [{','.join(heartbeat_waiting_set)}]")
            stopping_set = set(heartbeat_waiting_set)
            starting_set = set()
            try:
                async with asyncio.timeout(300):
                    while heartbeat_waiting_set:
                        await asyncio.sleep(1)
                        if k8_task.done() and k8_task.exception():
                            # Kubernetes gave up (say, no room to schedule a shard); no heartbeat is coming
                            await k8_task  # Re-raise exception
                        current_heartbeats = set(self._socket.remote_heartbeats())

                        just_stopped = stopping_set - current_heartbeats
                        if just_stopped:
                            await self.debug(ctx, f"Restarting shards: detected stop for [{','.join(just_stopped)}]")
                        starting_set |= just_stopped
                        stopping_set -= just_stopped

                        just_started = starting_set & current_heartbeats
                        if just_started:
                            await self.debug(ctx, f"Restarting shards: detected start for [{','.join(just_started)}]")
                        starting_set -= just_started
                        heartbeat_waiting_set -= just_started
            except TimeoutError:
                if k8_task:
                    await self.debug(ctx, f"Restarting shards: Timed out; awaiting k8 task")
                    await k8_task

                started_shards = []
                for shard in shards:
                    if shard not in heartbeat_waiting_set:
                        started_shards.append(shard)

                lines = []
                if heartbeat_waiting_set:
                    lines.append(f"Timed out waiting for shards [{','.join(heartbeat_waiting_set)}]")
                if started_shards:
                    lines.append(f"Restarted shards [{','.join(started_shards)}]")
                lines = "\n".join(lines)
                await self.debug(ctx, lines)
                await self.display(ctx, lines)
                raise

        if k8_task:
            await self.debug(ctx, f"Restarting shards: Success; awaiting k8 task")
            await k8_task

        await self.debug(ctx, f"Restarted shards [{','.join(shards)}]")

    def get_raffle_seed(self):
        '''Returns a raffle seed'''

        tz = timezone.utc
        now = datetime.now(tz)
        raffle_seed = "Default raffle seed for " + now.strftime('%Y-%m-%dT%H:%M:%S+00:00')
        if self._rreact["msg_contents"] is not None:
            raffle_seed = self._rreact["msg_contents"]

        return raffle_seed

    async def send_tablist_event(self, event_id, time, shard=None, destinations=("*",)):
        """Sends an event to display in the tab list

shard is who the event belongs to, by default this bot (its RabbitMQ host name). The plugin shows it after the event's name
for events it doesn't know, so it can carry text; it must not be the name of a real shard, as the plugin drops that
shard's events when it goes offline. destinations are the shards that show it."""
        event_data = {
            "shard": shard if shard is not None else config.RABBITMQ["host"],
            "eventName": event_id,
            "timeLeft": time,
            "status": "STARTING" if time > 0 else "IN_PROGRESS",
        }
        for destination in destinations:
            await self._socket.send_packet_async(destination, "monumenta.eventbroadcast.update", event_data)

    @contextlib.asynccontextmanager
    async def tablist_event(self, event_id, stop_time, shard=None, enabled=True, get_destinations=lambda: ["*"]):
        """Shows an event in the tab list for as long as the `async with` block runs

It counts down to stop_time, then shows the event as in progress. The plugin drops an event from the
tab list three minutes after its last update, so the event is sent again every 30 seconds. shard is as
for send_tablist_event. get_destinations is called each time, so shards that start later show it too."""
        if not enabled:
            yield
            return

        async def keep_sending():
            while True:
                seconds_left = max(0, int((stop_time - datetime.now(timezone.utc)).total_seconds()))
                try:
                    await self.send_tablist_event(event_id, seconds_left, shard, get_destinations())
                except Exception as e:
                    # A missed update is fixed by the next one; don't let it end the event
                    logger.warning("Failed to send the %s tab list event: %s", event_id, e)
                await asyncio.sleep(30)

        sender = asyncio.create_task(keep_sending())
        try:
            yield
        finally:
            # Waited for, so that a send it was in the middle of can't arrive after the event is cleared
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sender
            try:
                await self.send_tablist_event(event_id, -1, shard, get_destinations())
            except Exception as e:
                logger.warning("Failed to clear the %s tab list event; it expires by itself: %s", event_id, e)

    async def delete_in_background(self, ctx: discord.ext.commands.Context, path):
        """Renames a directory to 0_DELETING_<name>_<random>, then deletes it in the background; does nothing if it doesn't exist

The new name is in the same folder, so the rename is instant. Deleting a folder of old shards takes minutes, and nothing
waits for it: it reports in the channel when it's done. A folder already named 0_DELETING_ is deleted without renaming.
If the bot restarts first, the folder is left, and delete_leftovers_in_background() deletes it later."""
        path = path.rstrip("/")
        if not os.path.exists(path):
            return
        doomed = path
        if not os.path.basename(path).startswith("0_DELETING_"):
            doomed = os.path.join(os.path.dirname(path), f"0_DELETING_{os.path.basename(path)}_{uuid.uuid4().hex[:8]}")
            await self.run(ctx, ["mv", path, doomed])
        await self.display(ctx, f"Deleting {path} in the background")

        async def delete():
            try:
                await self.fast_delete(ctx, doomed)
                await self.display(ctx, f"Finished deleting {path}")
            except Exception:
                await self.display(ctx, f"**ERROR: Failed to delete {doomed}!**")
                await self.display_verbatim(ctx, traceback.format_exc())

        # asyncio keeps only a weak reference to a task, so the set holds it until it's done
        task = asyncio.create_task(delete())
        self._background_deletes.add(task)
        task.add_done_callback(self._background_deletes.discard)

    async def delete_leftovers_in_background(self, ctx: discord.ext.commands.Context, folder):
        """Deletes the 0_DELETING_ folders in folder that no running delete is working on, left when the bot restarted"""
        if self._background_deletes:
            # A running delete may be working on one of these folders
            return
        for name in sorted(os.listdir(folder)):
            if name.startswith("0_DELETING_"):
                await self.delete_in_background(ctx, os.path.join(folder, name))

    async def find_broken_links(self, ctx: discord.ext.commands.Context):
        """Lists the broken symbolic links in the server directory, except in folders that are being deleted"""
        # find fails if files disappear while it is looking, so it must not go into the 0_DELETING_ folders
        folders = [os.path.join(self._server_dir, name) for name in sorted(os.listdir(self._server_dir)) if not name.startswith("0_DELETING_")]
        await self.run(ctx, ["find", *folders, "-xtype", "l"], displayOutput=True)

    async def broadcast_command(self, cmd, server_type="minecraft", shard="*", ttl_seconds=None):
        """Broadcasts a command to all servers

        ttl_seconds, if specified, drops the command if a server hasn't received it within that many seconds
        """
        data = {
            "command": cmd
        }
        if server_type is not None:
            data["server-type"] = server_type
        await self._socket.send_packet_async(shard, "monumentanetworkrelay.command", data, ttl_seconds=ttl_seconds)

    async def broadcast_json_msg(self, json_msg, shard="*"):
        """Broadcasts a message to all players on all servers, or only on the given shard"""
        await self.broadcast_command("tellraw @a[all_worlds=true] " + json.dumps(json_msg, ensure_ascii=False, separators=(',', ':')), shard=shard)

    async def _gameplay_event_summary(self):
        msg = []

        now = datetime.utcnow()
        expired_threshhold = now - timedelta(minutes=3)

        # Sorting also makes a copy of the collection, allowing entries to be removed
        for event_id, event_map in sorted(self._gameplay_events.items()):
            for shard, gameplay_event in sorted(event_map.items()):
                if gameplay_event["last_update"] < expired_threshhold:
                    event_map.pop(shard, None)
                    continue

                event_details = self.get_event_details(event_id)
                display_name = event_details.get("display_name", f'{event_id} (no display name provided)')

                eta = gameplay_event.get("ETA", None)
                if eta:
                    eta_timestamp = get_discord_timestamp(eta, ":R")
                    msg.append(f'{display_name} is starting on {shard} {eta_timestamp}')
                else:
                    msg.append(f'{display_name} is in progress on {shard}')

        if not msg:
            msg.append("No events are currently in progress")

        return "\n".join(msg)

    async def _set_player_score(self, ctx: discord.ext.commands.Context, name: str, objective: str, value: int, displayOutput = False):
        message = f'Set score {objective}={value} via bot'

        ns = self._k8s.namespace
        if ns in ('stage', 'volt'):
            ns = 'play'

        await self.run(ctx, [os.path.join(_top_level, "rust/bin/redis_set_offline_player_score"), "redis://redis/", ns, name, objective, str(value), message], displayOutput=displayOutput)
        await self.broadcast_command(f"execute if entity {name} run scoreboard players set {name} {objective} {value}")


    async def _get_lockout_message(self):
        msg = []

        lockout_api = LockoutAPI(config.K8S_NAMESPACE)
        lockouts = await lockout_api.check_all()
        for _, lockout in sorted(lockouts.items()):
            msg.append(f'🔒 {lockout.discord_str()}')

        if not msg:
            msg.append('🔓 No lockouts are currently active')

        return "\n".join(msg)

    async def _get_last_stage_sync_message(self):
        last_stage_update_path = self._persistence_path / 'last_stage_sync.json'
        if not last_stage_update_path.is_file():
            return "Last sync was before the 4th of November, 2025"

        try:
            with open(last_stage_update_path, 'r', encoding='utf-8') as fp:
                stage_data = json.load(fp)
                unix_timestamp = int(stage_data.get("unix_timestamp", 0))
                absolute_timestamp = get_discord_timestamp(unix_timestamp, ':F')
                relative_timestamp = get_discord_timestamp(unix_timestamp, ':R')
                return f"Last sync with play was {absolute_timestamp} ({relative_timestamp})"
        except Exception:
            return "Could not read last stage sync file, despite it existing?"

        return "Could not get last sync time"

    # Infrastructure
    ################################################################################

    ################################################################################
    # Always listening actions

    async def action_dummy(self, ctx: discord.ext.commands.Context, _, message: discord.Message):
        '''Placeholder command; the real command did not load correctly.'''

        await self.display(ctx, "This command didn't load correctly!")
        await self.display(ctx, message.author.mention)

    async def action_help(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Lists commands available with this bot'''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()
        await self.help_internal(ctx, commandArgs, message.author)

    async def help_internal(self, ctx: discord.ext.commands.Context, commandArgs, author):
        '''Provides help for a specific command'''
        # any -v style arguments should go here
        target_command = " ".join(commandArgs)
        if len(commandArgs) == 0:
            helptext = '''__Available Actions__'''
            for command in self._commands:
                if self.check_permissions(command, author):
                    helptext += "\n**" + config.PREFIX + command + "**"
                else:
                    helptext += "\n~~" + config.PREFIX + command + "~~"
            helptext += f"\nRun `{config.PREFIX}help <command>` for more info."
        else:
            helptext = None
            for command in self._commands:
                if target_command not in [command, config.PREFIX + command]:
                    continue

                helptext = '''__Help on:__'''
                if self.check_permissions(command, author):
                    helptext += "\n**" + config.PREFIX + command + "**"
                else:
                    helptext += "\n~~" + config.PREFIX + command + "~~"
                command_help = (
                    self
                    ._commands[command]
                    .__doc__
                    .replace('{cmdPrefix}', config.PREFIX)
                )
                helptext += (
                    "```\n"
                    + escape_triple_backtick(command_help)
                    + "\n```"
                )

            if helptext is None:
                helptext = f'''Command {target_command!r} does not exist!'''

        await self.send_with_retry(ctx, helptext)

    async def action_list_bots(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        '''Lists currently running bots'''
        await self.send_with_retry(ctx, '`' + self._name + '`')

    async def action_select_bot(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Make specified bots start listening for commands; unlisted bots stop listening.

Syntax:
`{cmdPrefix}select [botName] [botName2] ...`
Examples:
`{cmdPrefix}select` - deselect all bots
`{cmdPrefix}select build` - select only the build bot
`{cmdPrefix}select play play2` - select both the play bots
`{cmdPrefix}select *` - select all bots'''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        if ('*' in commandArgs or self._name in commandArgs) ^ self._listening.isListening(message):
            self._listening.toggle(message)
            if self._listening.isListening(message):
                await self.display(ctx, self._name + " is now listening for commands.")
            else:
                await self.display(ctx, self._name + " is no longer listening for commands.")
        elif self._listening.isListening(message):
            await self.display(ctx, self._name + " is still listening for commands.")

    # Always listening actions
    ################################################################################

    async def action_batch(self, ctx: discord.ext.commands.Context, _, message: discord.Message):
        '''Run multiple commands at once'''
        orig_content = message.content
        commands = message.content.split("\n")
        for command in commands:
            if command.startswith("batch"):
                command = command[5:]
            elif command.startswith(f"{config.PREFIX}batch"):
                command = command[6:]

            if not command:
                continue
            command = command.strip()
            if not command.startswith(config.PREFIX):
                command = config.PREFIX + command
            message.content = command
            await self.handle_message(ctx, message)
        message.content = orig_content

    async def action_verbose(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        '''Toggle verbosity of discord messages'''

        self._debug = not self._debug

        await self.send_with_retry(ctx, f"Verbose messages setting: {self._debug}")

    async def action_test(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        '''Simple test action that does nothing'''

        await self.send_with_retry(ctx, "Testing successful!")

    async def action_test_priv(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        '''Test if user has permission to use restricted commands'''

        await self.send_with_retry(ctx, "You've got the power")

    async def action_test_unpriv(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        '''Test that a restricted command fails for all users'''

        await self.send_with_retry(ctx, "BUG: You definitely shouldn't have this much power")


    async def action_list_shards(self, ctx: discord.ext.commands.Context, _, inputMsg: discord.Message):
        '''Lists currently running shards on this server'''
        msg = None
        split_input_message = inputMsg.content.split(" ")

        if len(split_input_message) > 2 and split_input_message[2] == "summary":
            msg = await self._get_list_shards_str_summary()
        else:
            msg = await self._get_list_shards_str_long()

        await self.display(ctx, msg)

    async def _get_list_shards_str_status(self):
        """Get a status message formatted string"""
        shards = await self._shard_status.snapshot()

        buckets = {}
        for name, state in shards.items():
            reaction = state.reaction
            reaction_order = state.reaction_order
            last_change = (state.last_change // 60) * 60 # Round to the nearest minute

            if reaction_order not in buckets:
                buckets[reaction_order] = {
                    "reaction": reaction,
                    "shards": {},
                }
            bucket_shards = buckets[reaction_order]["shards"]
            if last_change not in bucket_shards:
                bucket_shards[last_change] = []
            bucket_shards[last_change].append(name)

        msg = []
        if len(shards) <= 0:
            msg.append("No shards to list")
        for _, bucket in sorted(buckets.items()):
            formatted_shards = []
            for last_change, shards_at_timestamp in sorted(bucket["shards"].items()):
                last_change_formatted = get_discord_timestamp(last_change, ':R')
                shards_at_timestamp = ', '.join(shards_at_timestamp)
                formatted_shards.append(f'{shards_at_timestamp} ({last_change_formatted})')
            msg.append(f'{bucket["reaction"]}: ' + '; '.join(formatted_shards))

        return "\n".join(msg)

    async def _get_list_shards_str_summary(self):
        """Get a `~list shard summary` formatted string"""
        shards = await self._shard_status.snapshot()

        buckets = {}
        for name, state in shards.items():
            reaction = state.reaction
            reaction_order = state.reaction_order

            if reaction_order not in buckets:
                buckets[reaction_order] = {
                    "reaction": reaction,
                    "shards": [],
                }
            buckets[reaction_order]["shards"].append(name)

        msg = []
        if len(shards) <= 0:
            msg.append("No shards to list")
        for _, bucket in sorted(buckets.items()):
            # Shard names only, separated by two spaces, so the list can be pasted into ~start/~stop
            msg.append(f'{bucket["reaction"]}: ' + '  '.join(bucket["shards"]))

        return "\n".join(msg)

    async def _get_list_shards_str_long(self):
        """Get a `~list shard` formatted string"""
        shards = await self._shard_status.snapshot()

        if not shards:
            return "No shards to list"

        # Table layout: the name and player count are in inline code (monospace, spaces preserved),
        # padded to a consistent width so the columns line up
        counts = {name: ('-' if state.player_count is None else str(state.player_count)) for name, state in shards.items()}
        name_width = max(len(name) for name in shards)
        count_width = max(len(count) for count in counts.values())

        msg = []
        for name, state in shards.items():
            msg.append(
                f'{state.reaction} `{name:<{name_width}} {counts[name]:>{count_width}}` players'
                f' since {get_discord_timestamp(state.last_change, ":R")}'
            )

        return "\n".join(msg)

    async def get_utc_offset(self):
        """Get the UTC offset used by the server network"""
        utc_offset_path = self._persistence_path / 'utc_offset.json'
        config = {
            "hours": -17
        }
        if utc_offset_path.is_file():
            config = json.loads(utc_offset_path.read_text(encoding='utf-8-sig'))
        try:
            return timedelta(**config)
        except Exception:
            return timedelta(hours=-17)

    async def _time_summary(self):
        """Display common time information"""
        utc_offset = await self.get_utc_offset()
        tz = timezone(utc_offset)
        monumenta_timezone = int(utc_offset / timedelta(hours=1))
        now = datetime.now(tz)
        now_skip_seconds = datetime(now.year, now.month, now.day, now.hour, now.minute, tzinfo=tz)
        today_start = datetime(now.year, now.month, now.day, 0, 0, tzinfo=tz)
        day_of_week_0_indexed = (today_start.weekday() + 3) % 7

        tomorrow_start = today_start + timedelta(days=1)
        new_week = today_start + timedelta(days=7 - day_of_week_0_indexed)

        today_format = now_skip_seconds.strftime(f'%-I:%M %p on %A the {int_to_ordinal(now_skip_seconds.day)} of %B, %Y')

        msg = []
        msg.append(f"Monumenta's local time (UTC{monumenta_timezone:+d})")
        msg.append("The following information is used for daily and weekly events, such as delve bounties, dungeon access, and the season pass. Note that this is not the same as weekly updates, which we use to release new content into the game and provide a fresh copy of the overworlds.")
        msg.append(f'It is currently `{today_format}`')
        msg.append(f'A new day begins {get_discord_timestamp(tomorrow_start, ":R")}')
        msg.append(f'A new week begins {get_discord_timestamp(new_week, ":R")} (every Friday)')
        return "\n".join(msg)

    async def action_list_instances(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        """List player dungeon instances"""
        rboard = RedisRBoard("play", redis_host="redis")
        inst_str = '```\n'
        inst_str += f"{'Dungeons' : <15}{'Used' : <15}"
        inst_str += "\n"
        for dungeon, dungeon_objective in self._dungeons.items():
            used = rboard.get("$Last", dungeon_objective)
            if used is not None:
                inst_str += f"{dungeon : <15}{used : <15}"
                inst_str += "\n"
            else:
                await self.display(ctx, f"Warning: Failed to load rboard values for {dungeon}")
        inst_str += "\n```"
        await self.display(ctx, inst_str)

    async def check_lockout(self, ctx: discord.ext.commands.Context, owner, shard):
        """Checks for a lockout on a shard

        owner may be a string for the owner ID, or a message whose author will be checked

        If found for another user, returns the lockout
        Otherwise, returns None
        """
        lockout_api = LockoutAPI(config.K8S_NAMESPACE)
        lockout = await lockout_api.check(shard)

        if lockout is None:
            return None

        if isinstance(owner, str):
            if owner == lockout.owner:
                return None
        else:
            if owner and owner.author.name == lockout.owner:
                return None

        await self.display(ctx, f'🔒 {lockout.discord_str()}')
        return lockout

    # pylint: disable=comparison-with-callable
    async def _start_stop_restart_common(self, ctx: discord.ext.commands.Context, cmd, message, action, wait_heartbeat=False):
        arg_str = message.content[len(config.PREFIX + cmd)+1:].strip()
        if arg_str.startswith("shard "):
            arg_str = arg_str[len("shard "):].strip()
        commandArgs = arg_str.split()

        # Kills the bot, causing k8s to restart it
        if arg_str == 'bot' and action in (self.stop, self.restart):
            if await self.check_lockout(ctx, message, self._name):
                return
            await self.send_with_retry(ctx, "Restarting bot. Note: This will not update the bot's image")
            sys.exit(0)

        shards_changed = []
        if '*' in commandArgs:
            for shard in self._shards:
                shards_changed.append(shard)
        else:
            for shard in self._shards:
                if shard in commandArgs:
                    shards_changed.append(shard)

        if not shards_changed:
            await self.display(ctx, "No specified shards on this server.")
        else:
            if action == self.stop:
                await self.display(ctx, f"Stopping shards [{','.join(shards_changed)}]...")
            elif action == self.start:
                await self.display(ctx, f"Starting shards [{','.join(shards_changed)}]...")
            elif action == self.restart:
                await self.display(ctx, f"Restarting shards [{','.join(shards_changed)}]...")

            try:
                await action(ctx, shards_changed, owner=message, wait_heartbeat=wait_heartbeat)
            except TimeoutError:
                await self.display(ctx, message.author.mention)
                return

            if action == self.stop:
                await self.display(ctx, f"Stopped shards [{','.join(shards_changed)}]")
            elif action == self.start:
                await self.display(ctx, f"Started shards [{','.join(shards_changed)}]")
            elif action == self.restart:
                await self.display(ctx, f"Restarted shards [{','.join(shards_changed)}]")

            await self.display(ctx, message.author.mention)

    async def action_lockout(self, ctx: discord.ext.commands.Context, _, message: discord.Message):
        """Provides help for lockout subcommands"""
        await self.help_internal(ctx, ["lockout check *"], message.author)
        await self.help_internal(ctx, ["lockout check"], message.author)
        await self.help_internal(ctx, ["lockout clear"], message.author)
        await self.help_internal(ctx, ["lockout claim"], message.author)

    async def action_lockout_check_all(self, ctx: discord.ext.commands.Context, _, message: discord.Message, prefix=()):
        """List all active shard lockouts

Syntax:
`{cmdPrefix}lockout check *`
"""

        yours = []
        others = []

        lockout_api = LockoutAPI(config.K8S_NAMESPACE)
        lockouts = await lockout_api.check_all()
        owner = message.author.name

        for _, lockout in sorted(lockouts.items()):
            line = f'🔒 {lockout.discord_str()}'

            if owner == lockout.owner:
                yours.append(line)
            else:
                others.append(line)

        if yours:
            yours.insert(0, 'Your active lockouts:')
        else:
            yours.append('🔓 You have no active lockouts')

        if others:
            others.insert(0, 'Other active lockouts:')
        else:
            others.append('🔓 There are no other active lockouts')

        msg = list(prefix) + yours + [''] + others
        await self.display(ctx, '\n'.join(msg))

    async def action_lockout_check(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        """Check shards for active lockouts

Syntax:
`{cmdPrefix}lockout check velocity valley isles orange'''
"""

        shards = message.content[len(config.PREFIX + cmd) + 1:].split()
        if not shards:
            await self.action_lockout_check_all(ctx, cmd, message)
            return

        yours = []
        others = []
        unlocked = []

        lockout_api = LockoutAPI(config.K8S_NAMESPACE)
        owner = message.author.name

        for shard in shards:
            lockout = await lockout_api.check(shard)

            if lockout is None:
                unlocked.append(f'🔓 {shard} has no active lockout')
                continue

            line = f'🔒 {lockout.discord_str()}'
            if owner == lockout.owner:
                yours.append(line)
            else:
                others.append(line)

        if yours:
            yours.insert(0, 'Your active lockouts:')
        else:
            yours.append('🔓 You have no active lockouts')

        if others:
            others.insert(0, 'Other active lockouts:')
        else:
            others.append('🔓 There are no other active lockouts')

        msg = []
        if unlocked:
            msg.append('\n'.join(unlocked))
        msg.append('\n'.join(yours))
        msg.append('\n'.join(others))

        await self.display(ctx, '\n\n'.join(msg))

    async def action_lockout_clear(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        """Clears lockouts on shards

Syntax:
`{cmdPrefix}lockout clear my valley isles`
`{cmdPrefix}lockout clear my *`
`{cmdPrefix}lockout clear * valley isles`
`{cmdPrefix}lockout clear * *`
"""

        args = message.content[len(config.PREFIX + cmd) + 1:].split()
        if len(args) < 2:
            await self.help_internal(ctx, ["lockout clear"], message.author)
            return

        who, *shards = args

        lockout_api = LockoutAPI(config.K8S_NAMESPACE)
        owner = message.author.name if who in ('me', 'my') else who
        for shard in shards:
            await lockout_api.clear(shard, owner)

        await self.action_lockout_check_all(ctx, cmd, message, prefix=['Remaining lockouts:', ''])

    async def action_lockout_claim(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        """Claim a lockout on a shard

Syntax:
`{cmdPrefix}lockout claim <shard> <minutes> <reason>`
`{cmdPrefix}lockout claim dev3 15 secret mob ability test`
`{cmdPrefix}lockout claim * 240 weekly update test`
`{cmdPrefix}lockout claim * 10080 beta testing all week`
"""

        args = message.content[len(config.PREFIX + cmd) + 1:].split()
        if len(args) < 3:
            await self.help_internal(ctx, ["lockout claim"], message.author)
            return

        shard, minutes, *reason = args
        reason = ' '.join(reason)

        lockout_api = LockoutAPI(config.K8S_NAMESPACE)
        owner = message.author.name
        lockout = await lockout_api.claim(shard, owner, minutes, reason)

        if lockout is None:
            await self.display(ctx, f'Failed to claim lockout; is Redis down?\n{message.author.mention}')
            return

        if lockout.owner != owner:
            await self.display(ctx, f'Failed to claim lockout due to existing claim\n{lockout.discord_str()}\n{message.author.mention}')
            return

        await self.display(ctx, f'Lockout claim successful:\n{lockout.discord_str()}')

    async def action_start(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Start specified shards.
Syntax:
`{cmdPrefix}start shard *`
`{cmdPrefix}start shard valley isles orange'''
        await self._start_stop_restart_common(ctx, cmd, message, self.start, wait_heartbeat=True)

    async def action_stop(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Stop specified shards.
Syntax:
`{cmdPrefix}stop shard *`
`{cmdPrefix}stop shard valley isles orange'''
        if message.content[len(config.PREFIX + cmd):].split()[:1] == ["at"]:
            # Never a list of shards. Only the bot that has the command answers, as several share a channel
            if "schedule" in self._commands:
                await self.display(ctx, f"Use `{config.PREFIX}schedule stop --at <minute> --shards velocity* --reason <reason>`; see `{config.PREFIX}help schedule`")
            return
        await self._start_stop_restart_common(ctx, cmd, message, self.stop)

    async def action_restart(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Restart specified shards.
Syntax:
`{cmdPrefix}restart shard *`
`{cmdPrefix}restart shard valley isles orange'''
        await self._start_stop_restart_common(ctx, cmd, message, self.restart, wait_heartbeat=True)


    async def action_view_scores(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''View player scores game-wide, not tied to a specific shard. Run without arguements for syntax.
Note: the values from this command could be at most 5 minutes behind the play server if the player is online.
Do not use for debugging quests or other scores that are likely to change often.'''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        cmd_str = os.path.join(_top_level, "utility_code/view_scores.py")
        while len(commandArgs) > 0:
            cmd_str = cmd_str + " " + commandArgs.pop(0)

        await self.run(ctx, cmd_str, displayOutput=True)
        await self.display(ctx, "Done")


    async def action_get_player_scores(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        """Get score for a player

Note: the values from this command could be at most 5 minutes behind the play server if the player is online.
Do not use for debugging quests or other scores that are likely to change often."""

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        cmd_str = os.path.join(_top_level, "utility_code/get_score.py")
        cmd_str = " ".join([cmd_str] + list(commandArgs))

        await self.run(ctx, cmd_str, displayOutput=True, ret=(0, 2))
        await self.display(ctx, "Done")


    async def action_set_player_scores(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Set score for a player. This will work for offline and online players (scores are set in both redis and by broadcastcommand)
        '''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:]
        lines = commandArgs.split("\n")
        setscores = 0
        for line in lines:
            line = line.strip()
            if len(line) == 0:
                # Skip blank lines
                continue

            commandArgs = line.split()

            if len(commandArgs) != 3:
                await self.display(ctx, f'Usage: {config.PREFIX + cmd} <playername> <objective> <value>')
                return

            name = commandArgs[0]
            objective = commandArgs[1]
            value = commandArgs[2]
            await self._set_player_score(ctx, name, objective, value, displayOutput=len(lines) < 5)
            setscores += 1

        await self.display(ctx, f"{setscores} player scores set both in redis (for offline players) and via broadcast (for online players)")

    async def action_player_content(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''A tool to check what content a player is in, or transfer one more more offline players.
Usage:
`{cmdPrefix}player content get NickNackGus` - tells you which content NickNackGus is in
`{cmdPrefix}player content histogram` - lists how many players are in each content
`{cmdPrefix}player content transfer NickNackGus playerplots Off to playerplots` - sends NickNackGus to playerplots content with the history message 'off to playerplots'
`{cmdPrefix}player content bulk_transfer lime,gray isles Some dungeons are closed` - sends everyone in lime and gray to the isles content with the history message 'some dungeons are closed'
`{cmdPrefix}player content reset NickNackGus Tutorial testing` - resets which content NickNackGus is in with the history message 'tutorial testing'; this sends him to the tutorial
'''

        commandArgs = message.content[len(config.PREFIX + "player content") + 1:].split()

        if len(commandArgs) == 0:
            await self.help_internal(ctx, ["player content"], message.author)
            return

        ns = self._k8s.namespace
        if ns in ('stage', 'volt'):
            ns = 'play'
        await self.run(ctx, [os.path.join(_top_level, "rust/bin/content_utils"), "redis://redis/", ns, *commandArgs], displayOutput=True)

    async def action_player_shard(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''A tool to check what shard a player is on, or transfer one more more offline players.
Usage:
`{cmdPrefix}player shard get NickNackGus` - tells you which shard NickNackGus is on
`{cmdPrefix}player shard histogram` - lists how many players are on each shard
`{cmdPrefix}player shard transfer NickNackGus playerplots` - sends NickNackGus to playerplots shard
`{cmdPrefix}player shard bulk_transfer depths-2,depths-3 depths` - sends everyone on depths-2/3 to the depths shard
`{cmdPrefix}player shard bulk_transfer betaplots,plots valley,valley-2,valley-3` - sends everyone on betaplots and plots to one of three valley shards
`{cmdPrefix}player shard reset NickNackGus` - resets which shard NickNackGus is on; this sends him to the tutorial
'''

        commandArgs = message.content[len(config.PREFIX + "player shard") + 1:].split()

        if len(commandArgs) == 0:
            await self.help_internal(ctx, ["player shard"], message.author)
            return

        ns = self._k8s.namespace
        if ns in ('stage', 'volt'):
            ns = 'play'
        await self.run(ctx, [os.path.join(_top_level, "rust/bin/shard_utils"), "redis://redis/", ns, *commandArgs], displayOutput=True)

    async def action_player_account_transfer(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Transfers player data from one account to another.

Usage: {cmdPrefix}player account transfer <sourceplayer> <destplayer>

This will transfer everything from <sourceplayer> to <destplayer> except their luckperms and plot access. You'll get a command to tranfer their luckperms info, including guilds. Plot access will have to be recreated by the player.

After transferring, source player data is backed up and then deleted. The source player can play again as a new player.

**Both players must be offline for this to work. The bot is not currently able to test for this, so you have to check manually!**
        '''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        if len(commandArgs) != 2:
            await self.help_internal(ctx, ["player account transfer"], message.author)
            return

        fromplayer = commandArgs[0]
        toplayer = commandArgs[1]
        backuppath = f"/home/epic/0_OLD_BACKUPS/0_PLAYERDATA_CHANGES/transfer_player_{fromplayer}_to_{toplayer}_{datestr()}"

        await self.run(ctx, [os.path.join(_top_level, "rust/bin/move_redis_data_between_players"), "redis://redis/", "play", fromplayer, toplayer, backuppath], displayOutput=True)
        await self.display(ctx, f"`{fromplayer}` has been wiped and moved to the tutorial. If this was a mistake, you can ask an operator to restore it from the backup in `{backuppath}`.")
        await self.display(ctx, f"`{toplayer}` has had their data overwritten by the data from {fromplayer}. If this was a mistake, you can roll the player back to before the transfer using the in-game /rollback command")
        await self.display(ctx, "**You still have to fix the player's LuckPerms data.**")
        await self.display(ctx, f"To do this, go in-game and run\n```\n/transferpermissions {fromplayer} {toplayer}\n```\nNote that `{fromplayer}` needs to be offline, and `{toplayer}` needs to be online. This will update all LuckPerms data (guilds, roles, etc) in one go.")

    async def action_player_transfer(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        """This command has been renamed to avoid confusion. Run one of these instead:

`{cmdPrefix}player shard transfer NickNackGus playerplots` - sends NickNackGus to playerplots shard
`{cmdPrefix}player shard bulk_transfer depths-2,depths-3 depths` - sends everyone on depths-2/3 to the depths shard
`{cmdPrefix}player shard bulk_transfer betaplots,plots valley,valley-2,valley-3` - sends everyone on betaplots and plots to one of three valley shards
`{cmdPrefix}player account transfer <sourceplayer> <destplayer>` - replaces `<destplayer>`'s data with that of `<sourceplayer>`

See these two help commands:
`{cmdPrefix}help player shard`
`{cmdPrefix}help player account transfer`
"""
        await self.help_internal(ctx, ["player transfer"], message.author)

    async def action_player_rollback(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Rolls a player back to the most recent weekly update

Usage: {cmdPrefix}player rollback <player>

This will roll a player back to the most recent weekly update data.

**Player must be offline for this to work. The bot is not currently able to test for this, so you have to check manually!**
        '''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        if len(commandArgs) != 1:
            await self.help_internal(ctx, ["player rollback"], message.author)
            return

        playername = commandArgs[0]
        rollbackpath = "/home/epic/play/m17/server_config/redis_data_initial"
        backuppath = f"/home/epic/0_OLD_BACKUPS/0_PLAYERDATA_CHANGES/rollback_player_{playername}_{datestr()}"

        await self.run(ctx, [os.path.join(_top_level, "rust/bin/player_backup_and_rollback"), "redis://redis/", "play", playername, rollbackpath, backuppath], displayOutput=True)
        await self.display(ctx, f"{playername} has been rolled back to the last weekly update. If this was a mistake, you can either fix it in-game using the `/rollback` command, or ask an operator to restore it from the backup in {backuppath}.")

    async def action_player_wipe(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Wipe's a player's data

Usage: {cmdPrefix}player wipe <player>

This remove player data for this player, but will NOT remove their luckperms groups (guilds, etc.)

**Player must be offline for this to work. The bot is not currently able to test for this, so you have to check manually!**
        '''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        if len(commandArgs) != 1:
            await self.help_internal(ctx, ["player wipe"], message.author)
            return

        playername = commandArgs[0]
        backuppath = f"/home/epic/0_OLD_BACKUPS/0_PLAYERDATA_CHANGES/wipe_player_{playername}_{datestr()}"

        await self.run(ctx, [os.path.join(_top_level, "rust/bin/remove_redis_player"), "redis://redis/", "play", playername, backuppath], displayOutput=True)

        await self.display(ctx, f"{playername} has had their data backed up and then wiped. If this was a mistake, ping an operator to restore it from the backup in `{backuppath}`. Note this only worked if the player is currently logged out.")

        await self.display(ctx, f"**This did not clear their luckperms data** (guilds, patreon, etc.). If the player is just resetting maybe this is fine, but if you're truly removing the account, go in game and run `/lp user {playername} clear`.")

    async def action_bad_name(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Add/remove/list bad playernames

Usage:
{cmdPrefix}badname add <name> [<name 2>] [<name 3> ...]
{cmdPrefix}badname remove <name> [<name 2>] [<name 3> ...]
{cmdPrefix}badname list [<page number or start of name>]'''

        PAGE_SIZE = 10

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        if len(commandArgs) < 1:
            await self.help_internal(ctx, ["badname"], message.author)
            return

        subcommand = commandArgs.pop(0).lower()
        r = redis.Redis(host="redis", port=6379)

        if subcommand == "add":
            if len(commandArgs) < 1:
                await self.display(ctx, "Expected one or more names to add")
                await self.help_internal(ctx, ["badname"], message.author)
                return

            await self.display(ctx, "(NYI) Adding " + " ".join(commandArgs))

        elif subcommand == "remove":
            if len(commandArgs) < 1:
                await self.display(ctx, "Expected one or more names to remove")
                await self.help_internal(ctx, ["badname"], message.author)
                return

            await self.display(ctx, "(NYI) Removing " + " ".join(commandArgs))

        elif subcommand == "list":
            starting_text = ''
            requested_page = 0

            if len(commandArgs) > 1:
                await self.display(ctx, "Expected one or more names to remove")
                await self.help_internal(ctx, ["badname"], message.author)
                return
            if len(commandArgs) == 1:
                try:
                    requested_page = int(commandArgs[0])
                except ValueError:
                    starting_text = commandArgs[0].lower()

            if requested_page > 0:
                await self.display(ctx, f"One moment, fetching list starting with page {requested_page}...")
            elif starting_text:
                await self.display(ctx, f"One moment, fetching list starting with {starting_text!r}...")
            else:
                await self.display(ctx, "One moment, fetching list...")
            badnames_bytes = r.smembers("badnames")
            num_badnames = len(badnames_bytes)

            current_page = 0
            lines_to_display = []
            for index, badname_bytes in enumerate(sorted(badnames_bytes)):
                current_page = math.ceil((index + 1) / PAGE_SIZE)
                if current_page < requested_page:
                    continue

                bad_name = badname_bytes.decode('utf-8')
                if bad_name < starting_text:
                    continue

                if requested_page <= 0:
                    requested_page = current_page

                escaped_bad_name = bad_name.replace('`', '\\`')
                lines_to_display.append(f"- {index + 1}: `{escaped_bad_name}`")

                if (index + 1) % PAGE_SIZE == 0:
                    # End of current page
                    break

            lines_to_display.append(f"Page {current_page}/{math.ceil(num_badnames / PAGE_SIZE)} ({num_badnames} bad names registered)")

            await self.display(ctx, '\n'.join(lines_to_display))

        else:
            await self.help_internal(ctx, ["badname"], message.author)

    async def action_market_ban(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Manage market bans

Usage:
{cmdPrefix}market ban list [<page number>]
{cmdPrefix}market ban check <name> [<name 2>] [<name 3> ...]
{cmdPrefix}market ban perm <name> [<name 2>] [<name 3> ...]
{cmdPrefix}market ban no_ping <name> [<name 2>] [<name 3> ...]
{cmdPrefix}market ban temp <days> <name> [<name 2>] [<name 3> ...]
{cmdPrefix}market ban unban <name> [<name 2>] [<name 3> ...]
'''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        if len(commandArgs) < 1:
            await self.help_internal(ctx, ["market ban"], message.author)
            return

        subcommand = commandArgs.pop(0).lower()

        if subcommand in ("list", "check"):
            await self.run(ctx, [os.path.join(_top_level, "utility_code/view_market_ban.py"), subcommand, *commandArgs], displayOutput=True)

        elif subcommand == "perm":
            if len(commandArgs) < 1:
                await self.help_internal(ctx, ["market ban"], message.author)
                return

            set_scores = 0
            for name in commandArgs:
                await self._set_player_score(ctx, name, "MarketBanned", -1, displayOutput=False)
                set_scores += 1
            await self.display(ctx, f"{set_scores} players permanently banned")

        elif subcommand == "no_ping":
            if len(commandArgs) < 1:
                await self.help_internal(ctx, ["market ban"], message.author)
                return

            set_scores = 0
            for name in commandArgs:
                await self._set_player_score(ctx, name, "MarketBanned", -2, displayOutput=False)
                set_scores += 1
            await self.display(ctx, f"{set_scores} players permanently banned")

        elif subcommand == "temp":
            if len(commandArgs) < 2:
                await self.help_internal(ctx, ["market ban"], message.author)
                return

            days = None
            try:
                days = int(commandArgs[0])
            except ValueError:
                await self.display(ctx, f"Invalid number of days {commandArgs[0]!r}")
                await self.help_internal(ctx, ["market ban"], message.author)
                return
            commandArgs.pop(0)

            if days < 1:
                await self.display(ctx, "Number of days must be at least 1")
                await self.help_internal(ctx, ["market ban"], message.author)
                return

            utc_offset = await self.get_utc_offset()
            tz = timezone(utc_offset)
            now_utc = datetime.now(timezone.utc)
            now_monumenta = now_utc.astimezone(tz)
            epoch_monumenta = datetime(1970, 1, 1, tzinfo=tz)
            daily_version = (now_monumenta - epoch_monumenta) // timedelta(days=1)

            score = daily_version + days
            if score >= 2**31:
                await self.display(ctx, "Cannot temporarily market ban players that far into the future. Chose a lower number of days, or permanently ban them.")
                await self.help_internal(ctx, ["market ban"], message.author)
                return

            today_start = datetime(now_monumenta.year, now_monumenta.month, now_monumenta.day, 0, 0, tzinfo=tz)
            ban_expiry_utc = today_start.astimezone(timezone.utc) + timedelta(days)
            discord_timestamp_full = get_discord_timestamp(ban_expiry_utc, ":F")
            discord_timestamp_relative = get_discord_timestamp(ban_expiry_utc, ":R")

            set_scores = 0
            for name in commandArgs:
                await self._set_player_score(ctx, name, "MarketBanned", score, displayOutput=False)
                set_scores += 1
            await self.display(ctx, f"{set_scores} players temporarily banned for {days} days, or until {discord_timestamp_full} ({discord_timestamp_relative})")

        elif subcommand == "unban":
            if len(commandArgs) < 1:
                await self.help_internal(ctx, ["market ban"], message.author)
                return

            set_scores = 0
            for name in commandArgs:
                await self._set_player_score(ctx, name, "MarketBanned", 0, displayOutput=False)
                set_scores += 1
            await self.display(ctx, f"{set_scores} players unbanned")

        else:
            await self.help_internal(ctx, ["market ban"], message.author)

    async def action_player_find(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Finds player names that match the specified string, case insensitive

Usage: {cmdPrefix}player find <search_string>
        '''

        commandArgs = message.content[len(config.PREFIX + cmd) + 1:].split()

        if len(commandArgs) != 1:
            await self.help_internal(ctx, ["player find"], message.author)
            return

        search_string = commandArgs[0].lower()

        r = redis.Redis(host="redis", port=6379)
        name2uuid = r.hgetall('name2uuid')
        uuid2name = r.hgetall('uuid2name')

        # We have two maps, name2uuid (a dict of names to UUID strings) and uuid2name (a dict of UUIDs to most recently seen names). Multiple names may map to the same UUID, indicating the player changed their name at some point. Each name will exist only once in uuid2name (indicating this is the player's current name), or not at all (indicating a past name for that player)
        # We want to find all names that match the search string, and summarize the uuid's of those matching players, along with indicating any prior names for that UUID
        # print the results in the format:
        #   uuid1: most recent name=name1, prior names=(name2, name3, ...
        #   uuid2: most recent name=name1, prior names=(name2, name3,...)
        # Only include the strings "most recent name=" and "prior names=" if more than one name exists for that UUID

        # Initialize an empty dictionary to store the results
        results = {}

        # Iterate over the name2uuid map
        for name, uuid in name2uuid.items():
            namestr = name.decode('utf-8')

            # Check if the name matches the search string
            if search_string in namestr.lower():
                # Retrieve the most recent name and prior names for this UUID
                uuidstr = uuid.decode('utf-8')
                current_name = uuid2name.get(uuid, None)
                current_namestr = None if current_name is None else current_name.decode('utf-8')
                if current_namestr is None:
                    await self.display(ctx, f"Found matching name {namestr} with uuid {uuidstr} but somehow this uuid is not in uuid2name, this should not happen. Skipping this name in results.")
                    continue

                result_entry = results.get(uuidstr, {
                    "most recent name":current_namestr,
                    "prior_names":[],
                })
                if namestr != current_namestr and namestr not in result_entry["prior_names"]:
                    result_entry["prior_names"].append(namestr)
                results[uuidstr] = result_entry

                if len(results) > 500:
                    await self.display(ctx, "More than 500 results, try a more specific search string.")
                    return

        # Scan through again to find names that don't match the search string but were previous names
        for name, uuid in name2uuid.items():
            uuidstr = uuid.decode('utf-8')
            for uuidmatch, result_entry in results.items():
                if uuidstr == uuidmatch:
                    namestr = name.decode('utf-8')
                    if namestr != result_entry["most recent name"] and namestr not in result_entry["prior_names"]:
                        result_entry["prior_names"].append(namestr)
                        results[uuidstr] = result_entry

        # Print the results to a list, then join the list and display it
        await self.display(ctx, f'{len(results)} matching players for search string "{search_string}":')
        resultstrlist = []
        for uuidstr, result_entry in results.items():
            if len(result_entry["prior_names"]) > 0:
                resultstrlist.append(f"{uuidstr}: most recent name= {result_entry['most recent name']}   prior names= {'  '.join(result_entry['prior_names'])}")
            else:
                resultstrlist.append(f"{uuidstr}: {result_entry['most recent name']}")
        await self.display_verbatim(ctx, "\n".join(resultstrlist))

    async def action_generate_instances(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Generates instances from dungeon worlds
Temporarily brings down the dungeon shard to generate dungeon instances.
Must be run before preparing the build server update bundle
If --debug argument is specified, will not stop dungeon shard before copying
'''

        debug = False
        if message.content[len(config.PREFIX + cmd) + 1:].strip() == "--debug":
            debug = True
            await self.display(ctx, "Debug mode enabled! Will only generate 5 of each dungeon, and will not cleanly copy the dungeon shard")

        await self.generate_instances_internal(ctx, mention=message.author.mention, debug=debug, owner=message)

    async def clear_tmpreset(self, ctx: discord.ext.commands.Context):
        """Deletes the previous update bundle's work folder"""
        await self.display(ctx, "Cleaning up old weekly update data...")
        await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpreset")
        await self.run(ctx, "mkdir -p /home/epic/5_SCRATCH/tmpreset")

    async def copy_dungeon_for_generation(self, ctx: discord.ext.commands.Context):
        """Copies the dungeon shard for instance generation; the shard should be stopped"""
        await self.display(ctx, "Copying the dungeon master copies...")
        await self.fast_copy(ctx, "/home/epic/project_epic/dungeon/", "/home/epic/5_SCRATCH/tmpreset/dungeon")

    async def generate_instances_from_copy(self, ctx: discord.ext.commands.Context):
        """Generates dungeon instances from the copy made by copy_dungeon_for_generation, then deletes the copy"""
        await self.display(ctx, "Generating dungeon instances (this may take a while)...")
        # Straight into TEMPLATE, because when prepare update bundle calls this it already holds the overworld shards
        instance_gen_arg = " --dungeon-path /home/epic/5_SCRATCH/tmpreset/dungeon/ --out-folder /home/epic/5_SCRATCH/tmpreset/TEMPLATE/"
        await self.run(ctx, os.path.join(_top_level, "utility_code/dungeon_instance_gen.py") + instance_gen_arg)

        await self.display(ctx, "Cleaning up instance generation temp files...")
        await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpreset/dungeon")
        await self.display(ctx, "Dungeon instance generation complete!")

    async def generate_instances_internal(self, ctx: discord.ext.commands.Context, mention=None, debug=False, owner=None):
        '''Internals of {cmdPrefix}generate instances'''

        await self.clear_tmpreset(ctx)

        if not debug:
            await self.display(ctx, "Stopping the dungeon shard...")
            await self.stop(ctx, "dungeon", owner=owner)

        await self.copy_dungeon_for_generation(ctx)

        if not debug:
            await self.display(ctx, "Restarting the dungeon shard...")
            await self.start(ctx, "dungeon", wait=False, owner=owner)

        await self.generate_instances_from_copy(ctx)
        if mention is not None:
            await self.display(ctx, mention)

    async def action_prepare_update_bundle(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''prepare update bundle <version> [--debug] [--skip-tests] [--skip-commit] [--skip-replacements]

Does several things:
- Runs the automation tests, stopping if any fail (skipped by --skip-tests)
- Deletes any existing update bundle
- Commits the data folder, runs autoformat on the data folder, printing errors, commits the autoformat, and tags the commit with <version> (skipped by --skip-commit)
- Stops valley, isles, ring and dungeon one at a time, and while each is stopped runs replacements on it (skipped by --skip-replacements) and copies it
- Runs replacements on structures (skipped by --skip-replacements)
- Generates dungeon instances from the dungeon copy
- Packages up the update bundle

If specified, --debug implies --skip-format, and --skip-replacements. Shards will not be stopped before copying data.
Generation will still run with the --debug argument, which skips stopping the dungeon shard

Must be run before starting the update on the play server
'''

        debug = False
        skip_tests = False
        skip_commit = False
        skip_replacements = False
        version = None
        args = message.content[len(config.PREFIX + cmd) + 1:].strip().split(" ")

        await self.display(ctx, "Update bundling started")

        if "--debug" in args:
            debug = True
            skip_commit = True
            skip_replacements = True
            await self.display(ctx, "--debug mode enabled! Will not stop shards before copying")

        if "--skip-commit" in args or skip_commit:
            skip_commit = True
            await self.display(ctx, "--skip-commit mode enabled! Will not commit, autoformat, or tag the data folder")

        if "--skip-replacements" in args or skip_replacements:
            skip_replacements = True
            await self.display(ctx, "--skip-replacements mode enabled! Will not run replacements")

        if "--skip-tests" in args:
            skip_tests = True
            await self.display(ctx, "--skip-tests mode enabled! Will not run the automation tests")

        # Check the version before warning anyone
        if not skip_commit:
            repo = git.Repo('/home/epic/project_epic/server_config/data')
            tags = sorted(repo.tags, key=lambda t: t.commit.committed_datetime)
            str_tags = [tag.name for tag in tags]
            latest_tag = str_tags[-1]

            for arg in args:
                if not arg.startswith("--") and len(arg) > 2:
                    version = arg
                    break

            if version is None:
                await self.display(ctx, f"Version must be specified. Latest version is {latest_tag}")
                await self.display(ctx, message.author.mention)
                return

            if version in str_tags:
                await self.display(ctx, f"Version {version} already exists. Latest version is {latest_tag}")
                await self.display(ctx, message.author.mention)
                return

        # Before anyone is warned, so a failure stops the bundle early
        if not skip_tests:
            await self.display(ctx, "Running the automation tests...")
            await self.run(ctx, ["pypy3", "-m", "pytest", "-q", "-p", "no:cacheprovider", os.path.join(_top_level, "tests")], displayOutput=True)

        # Stopped one at a time, in this order
        bundle_shards = ["valley", "isles", "ring", "dungeon"]

        tz = timezone.utc
        now = datetime.now(tz)
        second = timedelta(seconds=1)
        seconds_delay = 60
        stop_time = now + timedelta(seconds=seconds_delay)

        # Shown in the tab list from the announcement until the bundle is finished
        async with self.tablist_event("SCHEDULED_MAINTENANCE", stop_time, enabled=not debug):
            if not debug:
                await self.broadcast_json_msg([
                    "",
                    {"text": "[Alert] ", "color":"red"},
                    {"text": f"We're preparing an update bundle in {seconds_delay} seconds. These shards will be stopped one at a time, in this order: ", "color":"white"},
                    {"text": ", ".join(bundle_shards), "color":"red"},
                    {"text": ". Other shards remain available.", "color":"white"},
                ])
                await self.broadcast_command("execute as @a[all_worlds=true] at @s run playsounds @s @s master sound minecraft:entity.ravager.celebrate 1.0 2.0 1")

            async def await_warning_delay():
                await self.display(ctx, "Giving devs time to wrap up what they're doing")
                remaining_seconds = (stop_time - datetime.now(tz)) / second
                if remaining_seconds > 0:
                    await asyncio.sleep(remaining_seconds)

            if not skip_commit:
                await self.cd(ctx, '/home/epic/project_epic/server_config/data')
                await self.run(ctx, GIT_ADD_ALL)
                await self.run(ctx, ['git', 'commit', '-m', "Update bundle pre autoformat", '-s'], ret=[0, 1])
                await self.run(ctx, os.path.join(_top_level, "utility_code/autoformat_cleanup_loot_tables_and_quests.py"), displayOutput=True)
                await self.cd(ctx, '/home/epic/project_epic/server_config/data')
                await self.run(ctx, GIT_ADD_ALL)
                await self.run(ctx, ['git', 'commit', '-m', "Update bundle post autoformat", '-s'], ret=[0, 1])

            # Worlds copied from each overworld shard into the bundle
            overworld_worlds = {
                "valley": ["Project_Epic-valley", "azacor", "koal", "sanctum", "snowspirit", "verdant", "quests", "valleyinstancedquests"],
                "isles": ["Project_Epic-isles", "mist", "remorse", "quests", "islesinstancedquests"],
                "ring": ["Project_Epic-ring", "ampedcoven", "aurora", "godspore", "intruder", "land_of_storms", "portal", "quests", "ruin", "skr", "ringinstancedquests"],
            }

            await self.clear_tmpreset(ctx)

            if not debug:
                await await_warning_delay()

            # Each shard is stopped once. While it's stopped, its replacements run, and then it's copied: the overworld
            # shards into the bundle, and the dungeon shard to a work folder that instances are generated from below.
            # --debug copies the shards without stopping them.
            for i, shard in enumerate(bundle_shards):
                after = ", ".join(bundle_shards[i + 1:])
                # Shown under the maintenance event while the shard is processed, e.g. "Bundling isles (next: ring, dungeon)".
                # The plugin shows an event it doesn't know as its name followed by its shard field, which carries the text
                progress = f"{shard} (next: {after})" if after else f"{shard} (last)"
                async with self.tablist_event("BUNDLING", stop_time, shard=progress, enabled=not debug):
                    if not debug:
                        # Announced on every shard, as people move between shards while the bundle runs
                        await self.broadcast_json_msg([
                            "",
                            {"text": "[Alert] ", "color":"red"},
                            {"text": "Update bundle: stopping ", "color":"white"},
                            {"text": shard, "color":"red"},
                            {"text": f" now. Next: {after}." if after else " now, the last one.", "color":"white"},
                        ])
                        await self.broadcast_command("execute as @a[all_worlds=true] at @s run playsounds @s @s master sound minecraft:entity.ravager.celebrate 1.0 2.0 1")
                        await self.display(ctx, f"Stopping the {shard} shard...")
                        await self.stop(ctx, shard, owner=message)

                    if not skip_replacements:
                        await self.replace_stopped_shard(ctx, shard, do_prune=True)

                    if shard == "dungeon":
                        await self.copy_dungeon_for_generation(ctx)
                    else:
                        await self.display(ctx, f"Copying {shard}...")
                        await self.run(ctx, f"mkdir -p /home/epic/5_SCRATCH/tmpreset/TEMPLATE/{shard}")
                        for world in overworld_worlds[shard]:
                            await self.fast_copy(ctx, f"/home/epic/project_epic/{shard}/{world}", f"/home/epic/5_SCRATCH/tmpreset/TEMPLATE/{shard}/")

                    if not debug:
                        # Nothing after this needs the shard, so don't wait for it to come up
                        await self.display(ctx, f"Starting the {shard} shard again, without waiting for it...")
                        await self.start(ctx, shard, wait=False, owner=message)

            if not skip_replacements:
                await self.replace_structures(ctx)

            if not skip_commit:
                await self.cd(ctx, '/home/epic/project_epic/server_config/data')
                await self.run(ctx, GIT_ADD_ALL)
                await self.run(ctx, ['git', 'commit', '-m', "Update bundle post replacements", '-s'], ret=[0, 1])
                await self.run(ctx, ['git', 'tag', version])

            await self.generate_instances_from_copy(ctx)

            await self.display(ctx, "Copying purgatory...")
            await self.fast_copy(ctx, "/home/epic/project_epic/purgatory", "/home/epic/5_SCRATCH/tmpreset/TEMPLATE/")

            await self.display(ctx, "Sanitizing R1's items area...")
            await self.run(ctx, os.path.join(_top_level, "utility_code/sanitize_world.py") + " --world /home/epic/5_SCRATCH/tmpreset/TEMPLATE/valley/Project_Epic-valley --pos1 1140,0,2564 --pos2 1275,123,2811")
            await self.display(ctx, "Sanitizing R2's items area...")
            await self.run(ctx, os.path.join(_top_level, "utility_code/sanitize_world.py") + " --world /home/epic/5_SCRATCH/tmpreset/TEMPLATE/isles/Project_Epic-isles --pos1 1140,0,2564 --pos2 1275,123,2811")
            await self.display(ctx, "Sanitizing R3's items area...")
            await self.run(ctx, os.path.join(_top_level, "utility_code/sanitize_world.py") + " --world /home/epic/5_SCRATCH/tmpreset/TEMPLATE/ring/Project_Epic-ring --pos1 1140,0,2564 --pos2 1275,123,2811")

            # Delete old versions of symlinked plugin/mod jars so they don't pile up and get copied into the bundle
            await self.display(ctx, "Cleaning up old plugin and mod jars...")
            await self.run(ctx, os.path.join(_top_level, "utility_code/plugins_symlink_cleanup.py") + " /home/epic/project_epic/server_config/plugins")
            await self.run(ctx, os.path.join(_top_level, "utility_code/plugins_symlink_cleanup.py") + " /home/epic/project_epic/server_config/mods")

            await self.display(ctx, "Copying server_config...")
            await self.fast_copy(ctx, "/home/epic/project_epic/server_config", "/home/epic/5_SCRATCH/tmpreset/TEMPLATE/")

            # This collection of git commands creates a "blobless" clone of the data repo for deployment to the play server
            # This is much smaller than the full repo, only containing the current working set & commit history
            # All local changes and index are preserved exactly as if it was a full copy
            # To check out or interact with files on other branches, will require a way to authenticate against the minecraft-data git repo
            await self.display(ctx, "Compacting data git repo...")
            await self.cd(ctx, "/home/epic/5_SCRATCH/tmpreset/TEMPLATE/server_config")
            await self.run(ctx, "mv data data.orig")
            if debug:
                await self.run(ctx, "du -hs data.orig")
            await self.run(ctx, "git config --global uploadpack.allowFilter true")
            await self.run(ctx, "git clone --no-local --filter=blob:none --no-checkout data.orig data")
            if debug:
                await self.run(ctx, "du -hs data")
            await self.run(ctx, "rsync -a --exclude=.git data.orig/ data/")
            if debug:
                await self.run(ctx, "du -hs data")
            await self.cd(ctx, "data")
            await self.run(ctx, "git reset .", suppressStdErr=True)
            await self.run(ctx, "git remote set-url origin git@github.com:TeamMonumenta/minecraft-data.git")
            await self.cd(ctx, "..")
            await self.fast_delete(ctx, "data.orig")
            if debug:
                await self.run(ctx, "du -hs data")

            await self.display(ctx, "Packaging up update bundle...")
            await self.cd(ctx, "/home/epic/5_SCRATCH/tmpreset")
            await self.run(ctx, ["rm", "-f", "/home/epic/4_SHARED/project_epic_build_template.tgz"])
            await self.run(ctx, ["tar", "-I", "pigz --best", "-cf", "/home/epic/5_SCRATCH/tmpreset/project_epic_build_template.tgz", "TEMPLATE"])
            await self.run(ctx, ["mv", "/home/epic/5_SCRATCH/tmpreset/project_epic_build_template.tgz", "/home/epic/4_SHARED/project_epic_build_template.tgz"])

        await self.display(ctx, "Update bundle ready!")
        await self.display(ctx, message.author.mention)

    async def action_prepare_stage_bundle(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Prepares a bundle of whichever shards you want to update on stage.

`--debug` prepares the bundle without stopping shards.
`--skip-server-config` prepares the bundle without including the server_config folder (no plugins or data folder updates)
`--skip-replacements` prepares the bundle without running replacements on copied worlds (much faster)

Examples:
`{cmdPrefix}prepare stage bundle valley labs`
`{cmdPrefix}prepare stage bundle --debug valley labs`'''

        arg_str = message.content[len(config.PREFIX + cmd)+1:].strip()
        shards = arg_str.split()

        if len(shards) <= 0:
            await self.display(ctx, "No shards specified")
            return

        instance_gen_required = []
        main_shards = []
        debug = False
        copy_server_config = True
        run_replacements = True
        for shard in shards:
            if shard == "--debug":
                debug = True
                await self.display(ctx, "Debug mode enabled! Will not stop shards prior to copying")
            elif shard == "--skip-server-config":
                copy_server_config = False
                await self.display(ctx, "--skip-server-config specified, will not copy server_config folder (no plugins or data folder updates)")
            elif shard == "--skip-replacements":
                run_replacements = False
                await self.display(ctx, "--skip-replacements specified, will not run replacements on copied worlds")
            elif shard in ("valley", "isles", "ring",):
                main_shards.append(shard)
            elif shard in ["white", "orange", "magenta", "lightblue", "yellow", "lime", "pink", "gray", "lightgray", "cyan", "purple", "blue", "brown", "green", "red", "black", "teal", "forum", "tutorial", "reverie", "rush", "willows", "shiftingcity", "labs", "depths", "corridors", "gallery", "hexfall", "skt", "zenith", "indigo", "fortune"]:
                instance_gen_required.append(shard)
            else:
                await self.display(ctx, f"Unknown shard specified: {shard}; aborting")
                await self.display(ctx, message.author.mention)
                return

        await self.display(ctx, f"Starting stage bundle preparation for shards: [{' '.join(shards)}]")

        await self.display(ctx, "Cleaning up old stage data...")
        await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpstage")
        await self.run(ctx, "mkdir -p /home/epic/5_SCRATCH/tmpstage")

        if len(main_shards) > 0:
            # Need to copy primary shards

            for shard in main_shards:
                if not debug:
                    await self.display(ctx, f"Stopping {shard}...")
                    await self.stop(ctx, shard, owner=message)

                await self.run(ctx, f"mkdir -p /home/epic/5_SCRATCH/tmpstage/TEMPLATE/{shard}")
                worlds = [Path(path).name for path in World.enumerate_worlds(f"/home/epic/project_epic/{shard}")]
                await self.display(ctx, f"Copying worlds {' '.join(worlds)} from {shard}")
                for worldname in worlds:
                    await self.fast_copy(ctx, f"/home/epic/project_epic/{shard}/{worldname}", f"/home/epic/5_SCRATCH/tmpstage/TEMPLATE/{shard}/")

                # Copy the current warps
                await self.fast_copy(ctx, f"/home/epic/project_epic/{shard}/plugins/MonumentaWarps/warps.yml", f"/home/epic/5_SCRATCH/tmpstage/TEMPLATE/{shard}/")

                if not debug:
                    await self.display(ctx, f"Restarting {shard}...")
                    await self.start(ctx, shard, wait=False, owner=message)

                if run_replacements:
                    await self.display(ctx, f"Running replacements on copied version of {shard}...")
                    args = f" --worlds /home/epic/5_SCRATCH/tmpstage/TEMPLATE/{shard}"
                    await self.run(ctx, os.path.join(_top_level, "utility_code/replace_items.py") + args)
                    args = f" --worlds /home/epic/5_SCRATCH/tmpstage/TEMPLATE/{shard} --library-of-souls /home/epic/project_epic/server_config/data/plugins/all/LibraryOfSouls/souls_database.json"
                    await self.run(ctx, os.path.join(_top_level, "utility_code/replace_mobs.py") + args, displayOutput=True)

        if len(instance_gen_required) > 0:
            # Need to generate instances
            if not debug:
                await self.display(ctx, "Stopping the dungeon shard...")
                await self.stop(ctx, "dungeon", owner=message)

            await self.display(ctx, "Copying the dungeon master copies...")
            await self.fast_copy(ctx, "/home/epic/project_epic/dungeon/", "/home/epic/5_SCRATCH/tmpstage/dungeon")
            await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpstage/dungeon/cache")
            await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpstage/dungeon/plugins")

            if not debug:
                await self.display(ctx, "Restarting the dungeon shard...")
                await self.start(ctx, "dungeon", wait=False, owner=message)

            if run_replacements:
                await self.display(ctx, "Running replacements on copied dungeon masters...")
                args = " --worlds /home/epic/5_SCRATCH/tmpstage/dungeon"
                await self.run(ctx, os.path.join(_top_level, "utility_code/replace_items.py") + args)
                args = " --worlds /home/epic/5_SCRATCH/tmpstage/dungeon --library-of-souls /home/epic/project_epic/server_config/data/plugins/all/LibraryOfSouls/souls_database.json"
                await self.run(ctx, os.path.join(_top_level, "utility_code/replace_mobs.py") + args, displayOutput=True)

            await self.display(ctx, f"Generating dungeon instances for [{' '.join(instance_gen_required)}]...")
            instance_gen_arg = (" --dungeon-path /home/epic/5_SCRATCH/tmpstage/dungeon/" +
                                " --out-folder /home/epic/5_SCRATCH/tmpstage/TEMPLATE " +
                                " ".join(instance_gen_required))
            await self.run(ctx, os.path.join(_top_level, "utility_code/dungeon_instance_gen.py") + instance_gen_arg)

            await self.display(ctx, "Dungeon instance generation complete!")

        if copy_server_config:
            await self.display(ctx, "Copying server_config...")
            await self.run(ctx, "mkdir -p /home/epic/5_SCRATCH/tmpstage/TEMPLATE")
            await self.fast_copy(ctx, "/home/epic/project_epic/server_config", "/home/epic/5_SCRATCH/tmpstage/TEMPLATE/")

            if run_replacements:
                await self.display(ctx, "Running replacements on copied structures...")
                args = (" --schematics /home/epic/5_SCRATCH/tmpstage/TEMPLATE/server_config/data/structures"
                        + " --structures /home/epic/5_SCRATCH/tmpstage/TEMPLATE/server_config/data/generated"
                        + " --library-of-souls /home/epic/project_epic/server_config/data/plugins/all/LibraryOfSouls/souls_database.json")
                await self.run(ctx, os.path.join(_top_level, "utility_code/replace_items.py"
                                                 + " --schematics /home/epic/5_SCRATCH/tmpstage/TEMPLATE/server_config/data/structures"
                                                 + " --structures /home/epic/5_SCRATCH/tmpstage/TEMPLATE/server_config/data/generated"))
                await self.run(ctx, os.path.join(_top_level, "utility_code/replace_mobs.py") + args, displayOutput=True)

        await self.display(ctx, "Packaging up stage bundle...")
        await self.cd(ctx, "/home/epic/5_SCRATCH/tmpstage")

        await self.run(ctx, ["rm", "-f", "/home/epic/4_SHARED/stage_bundle.tgz"], None)
        await self.run(ctx, ["tar", "-I", "pigz --best", "-cf", "/home/epic/5_SCRATCH/tmpstage/stage_bundle.tgz", "TEMPLATE"])
        await self.run(ctx, ["mv", "/home/epic/5_SCRATCH/tmpstage/stage_bundle.tgz", "/home/epic/4_SHARED/stage_bundle.tgz"])

        await self.display(ctx, "Cleaning up stage temp files...")
        await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpstage")

        await self.display(ctx, "Stage bundle ready! Note that this includes all worlds on overworld shards, and weekly update does not!")
        await self.display(ctx, message.author.mention)

    async def action_apply_stage_bundle(self, ctx: discord.ext.commands.Context, _, message: discord.Message):
        '''Applies a bundle of whichever shards you want to update on stage. This takes no arguments.
You can create a bundle with `{cmdPrefix}prepare stage bundle`'''

        await self.display(ctx, "Unpacking stage bundle...")
        await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpreset")
        await self.run(ctx, "mkdir -p /home/epic/5_SCRATCH/tmpreset")
        await self.cd(ctx, "/home/epic/5_SCRATCH/tmpreset")
        await self.fast_copy(ctx, "/home/epic/4_SHARED/stage_bundle.tgz", "/home/epic/5_SCRATCH/tmpreset/stage_bundle.tgz")
        await self.run(ctx, "tar xzf /home/epic/5_SCRATCH/tmpreset/stage_bundle.tgz")
        await self.run(ctx, ["rm", "-f", "/home/epic/5_SCRATCH/tmpreset/stage_bundle.tgz"], None)

        await self.cd(ctx, "/home/epic/5_SCRATCH/tmpreset/TEMPLATE")
        folders_to_update = []
        expected_folders = ['server_config'] + list(self._shards.keys())

        for d in os.listdir("/home/epic/5_SCRATCH/tmpreset/TEMPLATE"):
            if not os.path.isdir(os.path.join("/home/epic/5_SCRATCH/tmpreset/TEMPLATE", d)):
                continue

            if d not in expected_folders:
                continue

            folders_to_update.append(d)

        if len(folders_to_update) < 1:
            await self.display(ctx, "Error: No stage folders to process? This is ok if this bundle doesn't include shards or server_config on this host.")
            await self.display(ctx, message.author.mention)
            return

        await self.display(ctx, f"Loading from stage bundle: [{' '.join(folders_to_update)}]")

        # Stop all shards
        await self.display(ctx, "Stopping all shards...")
        shards = await self._k8s.list()
        await self.stop(ctx, [shard for shard in self._shards if shard.replace('_', '') in shards], owner=message)
        shards = await self._k8s.list()
        for shard in [shard for shard in self._shards if shard.replace('_', '') in shards]:
            if shards[shard.replace('_', '')]['replicas'] != 0:
                await self.display(ctx, f"ERROR: shard {shard} is still running!")
                await self.display(ctx, message.author.mention)
                return

        if 'valley' in self._shards:
            await self.display(ctx, "Saving ops and banned players")
            await self.run(ctx, "mkdir -p /home/epic/4_SHARED/op-ban-sync/stage/")
            await self.fast_copy(ctx, f"{self._shards['valley']}/banned-ips.json", "/home/epic/4_SHARED/op-ban-sync/stage/")
            await self.fast_copy(ctx, f"{self._shards['valley']}/banned-players.json", "/home/epic/4_SHARED/op-ban-sync/stage/")
            await self.fast_copy(ctx, f"{self._shards['valley']}/ops.json", "/home/epic/4_SHARED/op-ban-sync/stage/")

        await self.cd(ctx, self._server_dir)
        await self.delete_in_background(ctx, f"{self._server_dir}/0_PREVIOUS")
        await self.run(ctx, "mkdir 0_PREVIOUS")

        await self.display(ctx, f"Moving [{' '.join(folders_to_update)}] to 0_PREVIOUS...")
        for folder in folders_to_update:
            await self.run(ctx, f"mv {folder} 0_PREVIOUS/", None)

        if "server_config" in folders_to_update:
            await self.display(ctx, "Getting new server config...")
            await self.run(ctx, f"mv /home/epic/5_SCRATCH/tmpreset/TEMPLATE/server_config {self._server_dir}/")
            folders_to_update.remove("server_config")

        if not folders_to_update:
            await self.display(ctx, f"`{self._name}` done. Note that only server_config was updated on this host! You probably want to **wait for other bots!**")
            await self.display(ctx, message.author.mention)
            return

        await self.display(ctx, "Running actual weekly update (this will take a while!)...")

        await self.run(ctx, os.path.join(_top_level, f"utility_code/weekly_update.py --last_week_dir {self._server_dir}/0_PREVIOUS/ --output_dir {self._server_dir}/ --build_template_dir /home/epic/5_SCRATCH/tmpreset/TEMPLATE/ -j 6 " + " ".join(folders_to_update)))

        for shard in folders_to_update:
            if shard in ["build",] or shard.startswith("bungee") or shard.startswith("velocity"):
                continue

            await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/stage/banned-ips.json", f"{self._shards[shard]}/")
            await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/stage/banned-players.json", f"{self._shards[shard]}/")
            await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/stage/ops.json", f"{self._shards[shard]}/")

        await self.display(ctx, "Generating per-shard config...")
        await self.cd(ctx, self._server_dir)
        await self.run(ctx, os.path.join(_top_level, "utility_code/gen_server_config.py --play " + " ".join(folders_to_update)))

        # TODO: Revert this once this new content launches!
        if "ring" in folders_to_update:
            await self.cd(ctx, f"{self._server_dir}/ring/plugins/MonumentaStructureManagement")
            await self.run(ctx, "rm -f config.yml")
            await self.run(ctx, "ln -s ../../../server_config/data/plugins/ring/MonumentaStructureManagement/newconfig.yml config.yml")
            await self.cd(ctx, self._server_dir)

        # Apply the warps from the build server, for the shards the bundle has them for
        for shard in folders_to_update:
            if not os.path.isfile(f"/home/epic/5_SCRATCH/tmpreset/TEMPLATE/{shard}/warps.yml"):
                continue
            await self.run(ctx, f"mkdir -p {self._server_dir}/{shard}/plugins/MonumentaWarps")
            await self.fast_copy(ctx, f"/home/epic/5_SCRATCH/tmpreset/TEMPLATE/{shard}/warps.yml", f"{self._server_dir}/{shard}/plugins/MonumentaWarps/warps.yml")

        await self.display(ctx, "Checking for broken symbolic links...")
        await self.find_broken_links(ctx)

        await self.display(ctx, f"`{self._name}` done. Note that this includes all worlds on overworld shards, and weekly update does not! **Make sure you wait for any other bots to finish!**")
        await self.display(ctx, message.author.mention)


    async def action_fetch_update_bundle(self, ctx: discord.ext.commands.Context, _, message: discord.Message):
        '''Dangerous!
Deletes in-progress weekly update info on the play server
Downloads the weekly update bundle from the build server and unpacks it'''

        await self.display(ctx, "Unpacking update bundle...")
        await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpreset")
        await self.run(ctx, "mkdir -p /home/epic/5_SCRATCH/tmpreset")
        await self.cd(ctx, "/home/epic/5_SCRATCH/tmpreset")
        await self.fast_copy(ctx, "/home/epic/4_SHARED/project_epic_build_template.tgz", "/home/epic/5_SCRATCH/tmpreset/project_epic_build_template.tgz")
        await self.run(ctx, "tar xzf /home/epic/5_SCRATCH/tmpreset/project_epic_build_template.tgz")
        await self.run(ctx, "rm -f /home/epic/5_SCRATCH/tmpreset/project_epic_build_template.tgz", None)
        await self.display(ctx, "Build server template data retrieved and ready for update.")
        await self.display(ctx, message.author.mention)

    async def action_schedule(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Stops or restarts shards, or turns on maintenance mode, at a set time, with a countdown for players

`{cmdPrefix}schedule stop|restart --at|--in <time> --shards <shards> [--reason <reason>]`
`{cmdPrefix}schedule maintenance --at|--in <time> [--reason <reason>]`
`{cmdPrefix}schedule list`
`{cmdPrefix}schedule cancel [id]`

--at takes a minute (the next time the clock is at that minute past the hour) or a Discord timestamp from `{cmdPrefix}get timestamp`.
--in takes a time from now, such as `15 minutes` or `1h30m`.
--shards takes running shards on any host, separated by spaces or commas. `*` is every shard and proxy, and `zenith*` is every shard starting with zenith.
--reason is shown to players. It goes last and doesn't need quotes.

Players are told up to an hour before. Only players on the affected shards see the countdown, or everyone if a proxy is one of them.
Schedules are kept if the bot restarts. One that comes due while the bot is down is reported, not run.

Examples:
`{cmdPrefix}schedule restart --in 15 minutes --shards zenith* --reason Plugin hotfix`
`{cmdPrefix}schedule stop --at 0 --shards * --reason Weekly update`
'''

        words = message.content[len(config.PREFIX + cmd):].split(maxsplit=1)
        action = words[0] if words else ""
        arguments = words[1] if len(words) > 1 else ""

        if action == "list" and not arguments:
            await self._schedule_list(ctx)
        elif action == "cancel":
            await self._schedule_cancel(ctx, arguments.strip())
        elif action in ("stop", "restart", "maintenance"):
            await self._schedule_add(ctx, f"{config.PREFIX}{cmd}", action, arguments, message)
        else:
            await self.help_internal(ctx, [cmd], message.author)

    async def _schedule_add(self, ctx: discord.ext.commands.Context, prog, action, arguments, message: discord.Message):
        """Checks a new scheduled action, saves it and starts waiting for its time"""
        try:
            unix_time, patterns, reason = parse_schedule(prog, action, arguments, datetime.now(timezone.utc))
        except CommandArgumentError as ex:
            await self.display_verbatim(ctx, str(ex))
            return

        shards = []
        if action != "maintenance":
            running = await self._running_shards()
            unmatched = unmatched_patterns(patterns, running)
            if unmatched:
                await self.display(ctx, f"No running shard matches `{' '.join(unmatched)}`, so nothing was scheduled")
                return
            shards = matching_shards(patterns, running)
            for shard in shards:
                lockout = await self.check_lockout(ctx, message.author.name, shard)
                if lockout and lockout.expiration.timestamp() > unix_time:
                    await self.display(ctx, "That lockout lasts past the scheduled time, so nothing was scheduled")
                    return

        scheduled = ScheduledAction(
            id=self._schedule_store.next_id(), action=action, time=unix_time, patterns=patterns, reason=reason,
            author_name=message.author.name, author_id=message.author.id, channel_id=message.channel.id, shards=shards,
        )
        self._schedule_store.save(scheduled)
        self._schedule_start(ctx, scheduled)

        text = f"Scheduled #{scheduled.id}: {scheduled.summary} at {get_discord_timestamp(unix_time, ':F')} ({get_discord_timestamp(unix_time, ':R')})"
        if shards:
            text += f"\nShards: {', '.join(shards)}"
        self._schedule_post(ctx, f"{text}\nCancel with `{prog} cancel {scheduled.id}`")

    async def _schedule_list(self, ctx: discord.ext.commands.Context):
        """Lists what is scheduled, soonest first"""
        lines = []
        for scheduled, _ in sorted(self._scheduled.values(), key=lambda entry: entry[0].time):
            lines.append(f"#{scheduled.id}: {scheduled.summary} at {get_discord_timestamp(scheduled.time, ':F')}"
                         f" ({get_discord_timestamp(scheduled.time, ':R')}) by `{scheduled.author_name}`")
        await self.display(ctx, "\n".join(lines) or "Nothing is scheduled")

    async def _schedule_cancel(self, ctx: discord.ext.commands.Context, id_text):
        """Cancels a scheduled action by its id, or the only one there is"""
        if not id_text and len(self._scheduled) == 1:
            id_text = str(next(iter(self._scheduled)))
        id_text = id_text.lstrip("#")
        if not id_text.isdecimal() or int(id_text) not in self._scheduled:
            await self.display(ctx, "Which one?" if self._scheduled and not id_text else "There is no scheduled action with that id")
            await self._schedule_list(ctx)
            return

        scheduled, task = self._scheduled[int(id_text)]
        if scheduled.seconds_left <= 0:
            await self.display(ctx, f"#{scheduled.id} has already started")
            return
        self._schedule_store.delete(scheduled.id)
        del self._scheduled[scheduled.id]
        task.cancel()
        self._schedule_post(ctx, f"Cancelled #{scheduled.id}: {scheduled.summary}")
        await self._schedule_tell_cancelled(scheduled)

    def resume_scheduled(self):
        """Picks up the actions that were scheduled before the bot restarted"""
        actions, errors = self._schedule_store.load()
        fallback_channel = self._bot.get_channel(config.CHANNELS[0])
        for path, ex in errors:
            logger.error("Can't read scheduled action %s: %s", path, ex)
            self._schedule_post(fallback_channel, f"**ERROR**: Can't read scheduled action `{path}`, so it won't run")
        for scheduled in actions:
            channel = self._bot.get_channel(scheduled.channel_id) or fallback_channel
            if scheduled.seconds_left > 0:
                self._schedule_start(channel, scheduled, resumed=True)
                self._schedule_post(channel, f"Still scheduled after a bot restart: #{scheduled.id}: {scheduled.summary}"
                                    f" {get_discord_timestamp(scheduled.time, ':R')}")
            elif channel is None:
                logger.error("No channel to report a missed scheduled action in; keeping it for the next start: %s", scheduled)
            else:
                self._schedule_store.delete(scheduled.id)
                self._schedule_post(channel, f"<@{scheduled.author_id}> #{scheduled.id}: {scheduled.summary} was due"
                                    f" {get_discord_timestamp(scheduled.time, ':R')}, but the bot restarted before finishing it."
                                    f" It won't be tried again; check `{config.PREFIX}list shards`")

    async def wait_for_scheduled(self):
        """Waits until nothing is scheduled any more"""
        while self._scheduled or self._schedule_posts:
            await asyncio.sleep(1)

    def _schedule_start(self, ctx: discord.ext.commands.Context, scheduled, resumed=False):
        """Starts waiting for a scheduled action's time"""
        task = asyncio.create_task(self._schedule_run(ctx, scheduled, resumed))
        self._scheduled[scheduled.id] = (scheduled, task)

    def _schedule_post(self, ctx: discord.ext.commands.Context, text):
        """Sends a message in the background, after the ones before it. The countdown never waits for Discord, which may be rate limiting the bot"""
        async def post():
            async with self._schedule_post_lock:
                try:
                    await self.display(ctx, text)
                except Exception:
                    logger.exception("Failed to send a message about a scheduled action: %s", text)

        task = asyncio.create_task(post())
        self._schedule_posts.add(task)
        task.add_done_callback(self._schedule_posts.discard)

    def _online_shards(self):
        """The names of the shards and proxies on any host that are sending heartbeats"""
        if self._socket is None:
            return set()
        return {name for name, heartbeat in self._socket.remote_heartbeats().items()
                if heartbeat.get("server-type", "minecraft") in ("minecraft", "proxy")}

    async def _running_shards(self, also=()):
        """The names of the shards and proxies on any host that are set to run

        Kubernetes doesn't say which deployments are shards, so those are the ones in this bot's config, the ones
        sending heartbeats, the names in also, and the ones named like a proxy.
        """
        deployments = await self._k8s.list()
        known = set(self._shards) | self._online_shards() | set(also) | {name for name in deployments if is_proxy(name)}
        return {name for name in known if deployments.get(name, {}).get("replicas") == 1}

    def _schedule_audience(self, scheduled):
        """The shards whose players are affected, as destinations for a broadcast"""
        if scheduled.action == "maintenance":
            return ["*"]
        affected = matching_shards(scheduled.patterns, self._online_shards() | set(scheduled.shards))
        return ["*"] if any(is_proxy(shard) for shard in affected) else affected

    async def _schedule_tell(self, destinations, text, highlight, rest):
        """Shows an alert to the players on some shards. Not getting through to them doesn't hold up the action"""
        try:
            for shard in destinations:
                await self.broadcast_json_msg([
                    "",
                    {"text": "[Alert] ", "color": "red"},
                    {"text": text, "color": "white"},
                    {"text": highlight, "color": "red"},
                    {"text": rest, "color": "white"},
                ], shard=shard)
        except Exception as ex:
            logger.warning("Failed to tell players about a scheduled action: %s", ex)

    async def _schedule_tell_cancelled(self, scheduled):
        """Tells everyone that an action isn't happening, if they were told that it would"""
        if scheduled.seconds_left < NOTICE_SECONDS:
            what = {"stop": "shutdown", "restart": "restart", "maintenance": "maintenance"}[scheduled.action]
            await self._schedule_tell(["*"], f"The {what} scheduled for ", self._schedule_clock(scheduled), " was cancelled.")

    @staticmethod
    def _schedule_clock(scheduled):
        return datetime.fromtimestamp(scheduled.time, timezone.utc).strftime('%I:%M %p UTC')

    async def _schedule_run(self, ctx: discord.ext.commands.Context, scheduled, resumed):
        """Waits for a scheduled action's time, counting down for players, then does it and reports the result"""
        # Players have been told already if the bot restarted within the last hour before it
        announce = not resumed or scheduled.seconds_left > NOTICE_SECONDS
        try:
            await asyncio.sleep(max(0, scheduled.seconds_left - NOTICE_SECONDS))

            stop_time = datetime.fromtimestamp(scheduled.time, timezone.utc)
            async with self.tablist_event("SCHEDULED_MAINTENANCE", stop_time, shard=f"schedule-{scheduled.id}",
                                          get_destinations=lambda: self._schedule_audience(scheduled)):
                await self._schedule_countdown(ctx, scheduled, announce=announce)
                self._schedule_post(ctx, f"Starting #{scheduled.id}: {scheduled.summary}")
                await self._schedule_act(scheduled)
            self._schedule_post(ctx, f"Finished #{scheduled.id}: {scheduled.summary} <@{scheduled.author_id}>")
        except LockoutException as ex:
            self._schedule_post(ctx, f"A lockout prevented #{scheduled.id}: {scheduled.summary} <@{scheduled.author_id}>\n{ex}")
            await self._schedule_tell_cancelled(scheduled)
        except Exception as ex:
            logger.exception("Scheduled action failed: %s", scheduled)
            text = str(ex) if isinstance(ex, ScheduleError) else repr(ex)
            self._schedule_post(ctx, f"**ERROR** in #{scheduled.id}: {scheduled.summary} <@{scheduled.author_id}>\n```\n{escape_triple_backtick(text)}\n```")

        # Not reached if the task is cancelled: when the bot is shutting down, the saved file is what resumes this
        self._schedule_store.delete(scheduled.id)
        self._scheduled.pop(scheduled.id, None)

    async def _schedule_countdown(self, ctx: discord.ext.commands.Context, scheduled, announce):
        """Returns at a scheduled action's time, having told players on the way

        announce is whether everyone is told at the start, and not only the players affected.
        """
        everyone = self._schedule_audience(scheduled) == ["*"]
        verb = {"stop": "stopping", "restart": "restarting", "maintenance": "going into maintenance"}[scheduled.action]
        end = "" if scheduled.reason[-1] in ".!?" else "."
        details = f". {scheduled.reason}{end}" + (" Check our Discord for details." if everyone else "")

        if announce:
            who = "Monumenta is" if everyone else f"{', '.join(scheduled.shards)} {'is' if len(scheduled.shards) == 1 else 'are'}"
            minutes = max(60, math.ceil(scheduled.seconds_left / 60) * 60)
            await self._schedule_tell(["*"], f"{who} {verb} at ", f"{self._schedule_clock(scheduled)} (in {format_time_left(minutes)})", details)

        for mark in COUNTDOWN:
            delay = scheduled.seconds_left - mark
            if delay < 0:
                continue
            await asyncio.sleep(delay)
            time_left = format_time_left(mark)
            if mark >= DISCORD_COUNTDOWN_END:
                self._schedule_post(ctx, f"#{scheduled.id}: {time_left} left")
            audience = self._schedule_audience(scheduled)
            await self._schedule_tell(audience, f"{'Monumenta' if everyone else 'This shard'} is {verb} in ", time_left, details)
            if mark == 15 and scheduled.action != "maintenance":
                try:
                    for shard in audience:
                        await self.broadcast_command('save-all', shard=shard)
                except Exception as ex:
                    logger.warning("Failed to save shards before a scheduled action: %s", ex)
        await asyncio.sleep(max(0, scheduled.seconds_left))

    async def _schedule_act(self, scheduled):
        """Does what was scheduled"""
        if scheduled.action == "maintenance":
            await self.broadcast_command('maintenance on', server_type="proxy")
            return

        shards = matching_shards(scheduled.patterns, await self._running_shards(also=scheduled.shards))
        if not shards:
            raise Exception("none of the shards are running any more")
        # All of them are checked before any is touched, so a lockout can't leave this half done
        lockout_api = LockoutAPI(config.K8S_NAMESPACE)
        for shard in shards:
            lockout = await lockout_api.check(shard)
            if lockout is not None and lockout.owner != scheduled.author_name:
                raise lockout.as_discord_exception()

        # Proxies go down first and come back last, so nobody is moved between shards that are stopping.
        # This uses Kubernetes directly, as self.stop() and self.start() wait for Discord. A step that fails doesn't
        # prevent the ones after it, but being cancelled does: the bot is exiting, and reports it when it is back.
        errors = []

        async def attempt(step, names):
            if names:
                try:
                    await step(names)
                except Exception as ex:
                    logger.exception("Part of a scheduled action failed: %s", scheduled)
                    errors.append(str(ex))

        proxies = [shard for shard in shards if is_proxy(shard)]
        others = [shard for shard in shards if not is_proxy(shard)]
        await attempt(self._k8s.stop, proxies)
        await attempt(self._k8s.stop, others)
        if scheduled.action == "restart":
            # Starting a shard whose old pod is still shutting down would have two servers using one world
            deployments = await self._k8s.list()
            stuck = [shard for shard in shards if "pod_name" in deployments[shard]]
            await attempt(self._k8s.start, [shard for shard in others if shard not in stuck])
            await attempt(self._k8s.start, [shard for shard in proxies if shard not in stuck])
            if stuck:
                errors.append(f"Not started again, as they took too long to stop: {', '.join(stuck)}")
        if errors:
            raise ScheduleError("\n".join(errors))

    async def action_stop_and_backup(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Dangerous!
Brings down all play server shards and backs them up in preparation for weekly update.
DELETES DUNGEON CORE PROTECT DATA'''

        await self.display(ctx, "Stopping all shards...")

        shards = await self._k8s.list()

        # Stop all shards
        await self.stop(ctx, [shard for shard in self._shards if shard.replace('_', '') in shards], owner=message)

        # Fail if any shards are still running
        await self.display(ctx, "Checking that all shards are stopped...")
        shards = await self._k8s.list()
        for shard in [shard for shard in self._shards if shard.replace('_', '') in shards]:
            if shards[shard.replace('_', '')]['replicas'] != 0:
                await self.display(ctx, f"ERROR: shard {shard!r} is still running!")
                await self.display(ctx, message.author.mention)
                return

        await self.display(ctx, "Deleting cache and select FAWE and CoreProtect data...")
        dirs_to_del = []
        for shard in self._shards:
            dirs_to_del.append(f"{self._shards[shard]}/cache")

            if shard not in ["build",]:
                dirs_to_del.append(f"{self._shards[shard]}/plugins/FastAsyncWorldEdit/clipboard")
                dirs_to_del.append(f"{self._shards[shard]}/plugins/FastAsyncWorldEdit/history")
                dirs_to_del.append(f"{self._shards[shard]}/plugins/FastAsyncWorldEdit/sessions")

            if shard in ["tutorial",]:
                dirs_to_del.append(f"{self._shards[shard]}/plugins/CoreProtect")

        # Wait for all of them even if one fails, so nothing is still being deleted when this command stops
        results = await asyncio.gather(*(self.fast_delete(ctx, path) for path in dirs_to_del), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result

        if "valley" in self._shards:
            await self.display(ctx, "Saving valley warps, ops, and banned players")
            await self.run(ctx, "mkdir -p /home/epic/4_SHARED/op-ban-sync/valley/plugins/")
            await self.fast_delete(ctx, "/home/epic/4_SHARED/op-ban-sync/valley/plugins/MonumentaWarps")
            await self.fast_copy(ctx, f"{self._shards['valley']}/banned-ips.json", "/home/epic/4_SHARED/op-ban-sync/valley/")
            await self.fast_copy(ctx, f"{self._shards['valley']}/banned-players.json", "/home/epic/4_SHARED/op-ban-sync/valley/")
            await self.fast_copy(ctx, f"{self._shards['valley']}/ops.json", "/home/epic/4_SHARED/op-ban-sync/valley/")
            await self.fast_copy(ctx, f"{self._shards['valley']}/plugins/MonumentaWarps/", "/home/epic/4_SHARED/op-ban-sync/valley/plugins/MonumentaWarps")

        if "isles" in self._shards:
            await self.display(ctx, "Saving isles warps")
            await self.run(ctx, "mkdir -p /home/epic/4_SHARED/op-ban-sync/isles/plugins/")
            await self.fast_delete(ctx, "/home/epic/4_SHARED/op-ban-sync/isles/plugins/MonumentaWarps")
            await self.fast_copy(ctx, f"{self._shards['isles']}/plugins/MonumentaWarps/", "/home/epic/4_SHARED/op-ban-sync/isles/plugins/MonumentaWarps")

        if "ring" in self._shards:
            await self.display(ctx, "Saving ring warps")
            await self.run(ctx, "mkdir -p /home/epic/4_SHARED/op-ban-sync/ring/plugins/")
            await self.fast_delete(ctx, "/home/epic/4_SHARED/op-ban-sync/ring/plugins/MonumentaWarps")
            if os.path.isdir(f"{self._shards['ring']}/plugins/MonumentaWarps"):
                await self.fast_copy(ctx, f"{self._shards['ring']}/plugins/MonumentaWarps/", "/home/epic/4_SHARED/op-ban-sync/ring/plugins/MonumentaWarps")
            await self.run(ctx, "mkdir -p /home/epic/4_SHARED/op-ban-sync/ring/plugins/MonumentaWarps")

        if config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Copying player data from redis")
            await self.run(ctx, os.path.join(_top_level, "rust/bin/redis_playerdata_save_load") + f" redis://redis/ play --output {self._server_dir}/server_config/redis_data_final")

            await self.display(ctx, "Copying market data from redis")
            await self.run(ctx, os.path.join(_top_level, "utility_code/market_itemdb_export.py") + f" redis play {self._server_dir}/server_config/redis_data_final")

        if self._zfs_snapshot_manager is None:
            await self.display(ctx, "**WARNING! Skipping snapshot! No ZFS snapshot manager configured!**")
        else:
            freespace = self._zfs_snapshot_manager.free("pool/nfs/play")
            await self.display(ctx, f"Currently {freespace} GB space available on this server")
            dataset = f"pool/nfs/play/{self._name}"
            snap = f"weekly_update_{datetime.now().strftime('%Y_%m_%d')}_pre"
            self._zfs_snapshot_manager.create(dataset, snap)
            await self.display(ctx, f"Snapshot created: {dataset}@{snap}")

        await self.display(ctx, "Backups complete! Ready for update.")
        await self.display(ctx, message.author.mention)

    async def action_get_raffle_seed(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        '''Gets the current raffle seed based on reactions'''

        if self._rreact["msg_contents"] is not None:
            await self.display(ctx, f"Current raffle seed is:\n```\n{self._rreact['msg_contents']}\n```")
        else:
            await self.display(ctx, "No current raffle seed")

    async def action_run_test_raffle(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Runs a test raffle (does not save results)'''

        commandArgs = message.content[len(config.PREFIX):].strip()
        dry_run = True
        if len(commandArgs) > len(cmd) + 1 and "actual" in commandArgs[len(cmd) + 1:].strip():
            dry_run = False

        if dry_run:
            await self.display(ctx, "Test raffle results:")
        else:
            await self.display(ctx, "Raffle results:")
        raffle_seed = self.get_raffle_seed()

        raffle_results = tempfile.mktemp()
        vote_raffle(raffle_seed, 'redis', raffle_results, dry_run=dry_run)
        await self.run(ctx, f"cat {raffle_results}", displayOutput=True)

    async def backup_snapshot_task(self, ctx: discord.ext.commands.Context, snapshot_dir: str, folder_name: str, backup_path: str):
        """Creates a backup archive of a ZFS snapshot directory, in the background

        Deliberately does not change the bot's working directory (which is global to the whole bot),
        so that other commands can be run while this is still going.
        """
        try:
            # Post-update archives hold everything under one top-level folder named after the server
            # directory (m17/server_config/..., m17/valley/...), as all the older ones in 1_ARCHIVE do. It keeps
            # archives from different hosts and weeks apart when unpacked side by side, and postprocess_archive.sh
            # and recombine_archive.sh rely on it: they re-pack an unpacked archive with `tar ... *`, which
            # would leave out any top-level dotfiles if the contents weren't inside that folder.
            # Tarring up the snapshot's '.' names the members ./whatever, so --transform renames them to
            # folder_name/whatever. Its rh flags apply the rename to member names and hard link targets only - without them
            # relative symlink targets would be rewritten too, which would break every plugin symlink.
            # Written under another name and renamed when complete, so that a backup cut short (the bot
            # restarting, say) can't be mistaken for a finished one
            partial_path = f"{backup_path}.partial"
            await self.run(ctx, ["tar", "--exclude=./0_PREVIOUS", "--exclude=./0_DELETING_*", "--transform", f"flags=rh;s|^\\.|{folder_name}|", "-I", "pigz --best", "-cf", partial_path, "-C", snapshot_dir, "."])
            await self.run(ctx, ["mv", partial_path, backup_path])
            await self.display(ctx, f"Post-update backup complete: `{backup_path}`")
        except Exception:
            await self.display(ctx, "**ERROR: Post-update backup failed!**")
            await self.display_verbatim(ctx, traceback.format_exc())

    async def action_weekly_update(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Dangerous!
Performs the weekly update on the play server. Requires StopAndBackupAction.
Maintenance mode is on when the proxies are started again.

`{cmdPrefix}weekly update [first phase] [--last <phase>] [--skip <phase> <phase>,<phase>...]`
Runs phases from the first phase (default 0) to the last (default all), leaving out skipped ones.
Skipped phases can be separated by spaces or commas, and --skip can be given more than once.'''

        parser = CommandArgumentParser(f"{config.PREFIX}{cmd}")
        parser.add_argument("first", nargs="?", type=int, default=0, metavar="first phase")
        parser.add_argument("--last", type=int, default=math.inf, metavar="<phase>")
        parser.add_argument("--skip", type=comma_separated_ints, nargs="+", action="extend", default=[], metavar="<phase>")
        try:
            args = parser.parse_text(message.content[len(config.PREFIX + cmd):])
            if min(args.first, args.last) < 0:
                parser.error("phases can't be negative")
            if args.first > args.last:
                parser.error(f"the first phase ({args.first}) is after the last ({args.last})")
        except CommandArgumentError as ex:
            await self.display(ctx, str(ex))
            return
        min_phase = args.first
        max_phase = args.last
        # Each value given to --skip is a list, from comma_separated_ints
        skip_phases = {number for value in args.skip for number in value}

        def phase(number):
            return min_phase <= number <= max_phase and number not in skip_phases

        phase_text = f"Starting from phase {min_phase}"
        if max_phase < math.inf:
            phase_text += f", ending after phase {max_phase}"
        if skip_phases:
            phase_text += f", skipping phases {', '.join(str(x) for x in sorted(skip_phases))}"
        await self.display(ctx, f"{phase_text} at <t:{int(time.time())}:F>")

        # Stop and backup saves the player data that phase 6 uses, even where it takes no backups (stage, volt).
        # It is in server_config until phase 4 moves server_config to 0_PREVIOUS
        if min_phase <= 6 and config.COMMON_WEEKLY_UPDATE_TASKS:
            redis_data_final = f"{self._server_dir}/server_config/redis_data_final"
            if min_phase > 4:
                redis_data_final = f"{self._server_dir}/0_PREVIOUS/server_config/redis_data_final"
            if not os.path.isdir(redis_data_final):
                await self.display(ctx, f"ERROR: `{redis_data_final}` doesn't exist. Run `{config.PREFIX}stop and backup` first.")
                await self.display(ctx, message.author.mention)
                return

        await self.run(ctx, "mkdir -p /home/epic/1_ARCHIVE")
        await self.run(ctx, "mkdir -p /home/epic/0_OLD_BACKUPS")

        r = redis.Redis(host="redis", port=6379)
        if phase(0):
            r.set('monumenta:automation:weekly_update_common_done', 'False')
            common_done = r.get('monumenta:automation:weekly_update_common_done').decode("utf-8")
            await self.display(ctx, "Marked common update tasks as not done")
            if common_done != "False":
                raise Exception(f"Tried to set common_done = False but got {common_done} back!")

        # Fail if any shards are still running
        if phase(1):
            await self.display(ctx, "Checking that all shards are stopped...")
            shards = await self._k8s.list()
            for shard in [shard for shard in self._shards if shard.replace('_', '') in shards]:
                if shards[shard.replace('_', '')]['replicas'] != 0:
                    await self.display(ctx, f"ERROR: shard {shard!r} is still running!")
                    await self.display(ctx, message.author.mention)
                    return

        # Sanity check to make sure this script is going to process everything that it needs to
        # (listed outside the phase, as phase 4 needs the list too)
        files = os.listdir(self._server_dir)
        if phase(2):
            for f in files:
                if f not in ["server_config", "0_PREVIOUS"] and f not in self._shards and not f.startswith("0_DELETING_"):
                    await self.display(ctx, f"ERROR: {self._server_dir} directory contains file {f} which will not be processed!")
                    await self.display(ctx, message.author.mention)
                    return

        # Delete previous update data and move current data to 0_PREVIOUS
        await self.cd(ctx, self._server_dir)
        if phase(3):
            await self.delete_leftovers_in_background(ctx, self._server_dir)
            await self.delete_in_background(ctx, f"{self._server_dir}/0_PREVIOUS")
            await self.run(ctx, "mkdir 0_PREVIOUS")

        # Move everything to 0_PREVIOUS except proxies and build
        if phase(4):
            await self.display(ctx, "Moving everything except proxies and build to 0_PREVIOUS...")
            for f in files:
                if f not in ["0_PREVIOUS", "build",] and not f.startswith("bungee") and not f.startswith("velocity") and not f.startswith("0_DELETING_"):
                    await self.run(ctx, f"mv {f} 0_PREVIOUS/")

        if phase(5):
            await self.display(ctx, "Getting new server config...")
            await self.run(ctx, f"mv /home/epic/5_SCRATCH/tmpreset/TEMPLATE/server_config {self._server_dir}/")

        if phase(6) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Copying playerdata...")
            await self.run(ctx, f"mv {self._server_dir}/0_PREVIOUS/server_config/redis_data_final {self._server_dir}/server_config/redis_data_initial")

        if phase(7) and "purgatory" in self._shards:
            await self.display(ctx, "Copying purgatory...")
            await self.fast_delete(ctx, f"{self._shards['purgatory']}")
            await self.run(ctx, f"mv /home/epic/5_SCRATCH/tmpreset/TEMPLATE/purgatory {self._shards['purgatory']}")

        if phase(8) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Clearing temporary redis values")
            r.delete('play:zenithcharmdupecheck')

        if phase(9) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Running score changes for players and moving them to spawn...")
            await self.run(ctx, os.path.join(_top_level, "rust/bin/weekly_update_player_scores") + f" {self._server_dir}/server_config/redis_data_initial")

        if phase(10) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Running item replacements for players...")
            await self.run(ctx, os.path.join(_top_level, "utility_code/weekly_update_player_data.py") + f" --world {self._server_dir}/server_config/redis_data_initial --datapacks {self._server_dir}/server_config/data/datapacks -j {config.CPU_COUNT}")

        if phase(11) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Loading player data back into redis...")
            await self.run(ctx, os.path.join(_top_level, "rust/bin/redis_playerdata_save_load") + f" redis://redis/ play --input {self._server_dir}/server_config/redis_data_initial 1")

        if phase(12) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Loading market data back into redis")
            await self.run(ctx, os.path.join(_top_level, "utility_code/market_itemdb_import.py") + f" redis play {self._server_dir}/server_config/redis_data_initial")

        ########################################
        # Raffle

        if phase(13) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Raffle results:")
            raffle_seed = self.get_raffle_seed()
            if self._rreact["msg_contents"] is not None:
                raffle_seed = self._rreact["msg_contents"]

            raffle_results = tempfile.mktemp()
            vote_raffle(raffle_seed, 'redis', raffle_results)
            await self.run(ctx, f"cat {raffle_results}", displayOutput=True)
            await self.display(ctx, message.author.mention)

        # Raffle
        ########################################

        if phase(14) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Refreshing leaderboards")
            await self.run(ctx, os.path.join(_top_level, "rust/bin/leaderboard_update_redis") + " redis://redis/ play " + os.path.join(self._server_dir, "server_config/data/scriptedquests/leaderboards"))

        if phase(15) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Restarting rabbitmq")
            await self.restart(ctx, "rabbitmq", owner=message)

        if phase(16) and config.COMMON_WEEKLY_UPDATE_TASKS:
            await self.display(ctx, "Marking common tasks as complete")
            r.set('monumenta:automation:weekly_update_common_done', 'True')

        if phase(17):
            await self.display(ctx, "Waiting for common tasks to complete...")
            while True:
                common_done = r.get('monumenta:automation:weekly_update_common_done').decode("utf-8")
                if common_done == "True":
                    await self.display(ctx, "Detected common tasks are complete, proceeding with update")
                    break

                # Not done yet, wait a bit before polling
                await asyncio.sleep(5)

        if phase(18):
            await self.display(ctx, "Running actual weekly update (this will take a while!)...")
            await self.run(ctx, os.path.join(_top_level, f"utility_code/weekly_update.py --last_week_dir {self._server_dir}/0_PREVIOUS/ --output_dir {self._server_dir}/ --build_template_dir /home/epic/5_SCRATCH/tmpreset/TEMPLATE/ -j {config.CPU_COUNT} " + " ".join(self._shards)))

        # weekly_update.py was the last use of 0_PREVIOUS
        if phase(19):
            await self.delete_in_background(ctx, f"{self._server_dir}/0_PREVIOUS")

        if phase(20):
            await self.display(ctx, "Pruning scores from expired instances...")
            for shard in self._shards:
                if shard not in ["build",] and not shard.startswith("bungee") and not shard.startswith("velocity"):
                    await self.run(ctx, os.path.join(_top_level, f"utility_code/prune_scores.py -j {config.CPU_COUNT} {self._shards[shard]}"))

        if phase(21):
            for shard in self._shards:
                if shard not in ["build",] and not shard.startswith("bungee") and not shard.startswith("velocity"):
                    await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/valley/banned-ips.json", f"{self._shards[shard]}/")
                    await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/valley/banned-players.json", f"{self._shards[shard]}/")
                    await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/valley/ops.json", f"{self._shards[shard]}/")

                if os.path.isdir(f"{self._shards[shard]}/Project_Epic-valley"):
                    await self.run(ctx, f"mkdir -p {self._shards[shard]}/plugins")
                    await self.fast_delete(ctx, f"{self._shards[shard]}/plugins/MonumentaWarps")
                    await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/valley/plugins/MonumentaWarps/", f"{self._shards[shard]}/plugins/MonumentaWarps")

                if os.path.isdir(f"{self._shards[shard]}/Project_Epic-isles"):
                    await self.run(ctx, f"mkdir -p {self._shards[shard]}/plugins")
                    await self.fast_delete(ctx, f"{self._shards[shard]}/plugins/MonumentaWarps")
                    await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/isles/plugins/MonumentaWarps/", f"{self._shards[shard]}/plugins/MonumentaWarps")

                if os.path.isdir(f"{self._shards[shard]}/Project_Epic-ring"):
                    await self.run(ctx, f"mkdir -p {self._shards[shard]}/plugins")
                    await self.fast_delete(ctx, f"{self._shards[shard]}/plugins/MonumentaWarps")
                    await self.fast_copy(ctx, "/home/epic/4_SHARED/op-ban-sync/ring/plugins/MonumentaWarps/", f"{self._shards[shard]}/plugins/MonumentaWarps")

        await self.cd(ctx, self._server_dir)
        if phase(22):
            # This also turns on maintenance mode on the proxies
            await self.display(ctx, "Generating per-shard config...")
            await self.run(ctx, os.path.join(_top_level, "utility_code/gen_server_config.py --play " + " ".join(self._shards.keys())))

        if phase(23):
            await self.display(ctx, "Checking for broken symbolic links...")
            await self.find_broken_links(ctx)

        # Also used by the backup phase below to find the snapshot to back up from
        snap = f"weekly_update_{datetime.now().strftime('%Y_%m_%d')}_post"

        if phase(24):
            if self._zfs_snapshot_manager is None:
                await self.display(ctx, "**WARNING! Skipping snapshot! No ZFS snapshot manager configured!**")
            else:
                dataset = f"pool/nfs/play/{self._name}"
                self._zfs_snapshot_manager.create(dataset, snap)
                await self.display(ctx, f"Snapshot created: {dataset}@{snap}")

        # Made from the post-update snapshot, so only where there is one: play. Stage and volt have no snapshot manager,
        # and 1_ARCHIVE isn't mounted there, so that they can't overwrite play's backups
        if phase(25) and self._zfs_snapshot_manager is not None:
            if self._post_update_backup_task is not None and not self._post_update_backup_task.done():
                raise Exception("The previous post-update backup is still running; wait for it to finish, then resume at this phase")

            folder_name = self._server_dir.strip("/").split("/")[-1]
            backup_path = f"/home/epic/1_ARCHIVE/{folder_name}_post_reset_{datestr()}.tgz"
            snapshot_dir = f"{self._server_dir}/.zfs/snapshot/{snap}"

            # The snapshot manager may take a few seconds to create the snapshot after being asked
            for _ in range(30):
                if os.path.isdir(snapshot_dir):
                    break
                await asyncio.sleep(1)
            else:
                raise Exception(f"The post-update snapshot {snapshot_dir} didn't appear within 30 seconds")

            # Nothing can change underneath a snapshot, so this backup doesn't need to hold up starting
            # the shards back up - run it in the background and report when it finishes
            await self.display(ctx, f"Backing up post-update artifacts from snapshot `{snap}` in the background...")
            self._post_update_backup_task = asyncio.create_task(self.backup_snapshot_task(ctx, snapshot_dir, folder_name, backup_path))

        if phase(26) and config.COMMON_WEEKLY_UPDATE_TASKS:
            # Exports the items in the loot tables for the wiki/compendium and the refined creative inventory mod
            await self.display(ctx, "Exporting loot table items...")
            items_export_dir = f"{self._server_dir}/server_config/data/items"
            await self.run(ctx, f"mkdir -p {items_export_dir}")
            await self.run(ctx, os.path.join(_top_level, "utility_code/export_loot_table_items.py") + f" --server-dir {self._server_dir} {items_export_dir}/items-export.json /home/epic/5_SCRATCH/rci")

        await self.display(ctx, f"`{self._name}` done at <t:{int(time.time())}:F>. **Please wait for any other bots to finish.**")
        await self.display(ctx, message.author.mention)

    async def action_stage(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        ''' Stops all stage server shards
Copies the current play server over to the stage server.
Archives the previous stage server contents under 0_PREVIOUS '''

        # Just in case...
        if not config.STAGE_SOURCE:
            raise Exception("WARNING: bot doesn't have stage source, aborting")

        log_level = config.RABBITMQ.get("log_level", 20)

        # Stop all shards belonging to this bot instance
        # This will fail if there's a lockout in place, so do this at the beginning
        shards = await self._k8s.list()
        await self.display(ctx, f"Stopping shards {', '.join([shard for shard in self._shards if shard in shards])}")
        await self.stop(ctx, [shard for shard in self._shards if shard in shards], owner=message)

        await self.display(ctx, "Removing previous 0_STAGE directories")
        await self.fast_delete(ctx, f"{self._server_dir}/0_STAGE")
        await self.run(ctx, f"mkdir {self._server_dir}/0_STAGE")

        tasks = []
        port = 1111
        for server_name in config.STAGE_SOURCE:
            await self.display(ctx, f"Starting receive task on port {port}")
            task = asyncio.get_event_loop().create_task(self.stage_receive_data_task(ctx, port))
            tasks.append(task)
            port += 1

        await asyncio.sleep(15)

        async with SocketManager("rabbitmq.play", "stagebot", callback=None, log_level=log_level) as play_broker:
            port = 1111
            for server_name in config.STAGE_SOURCE:
                server_section = config.STAGE_SOURCE[server_name]
                stage_msg = {
                    "shards": server_section["shards"],
                    "address": f"{config.RABBITMQ['name']}.{config.K8S_NAMESPACE}",
                    "port": port,
                }
                await self.display(ctx, f"Sending request to {server_section['queue_name']} with config {pformat(stage_msg)}")
                await play_broker.send_packet_async(server_section["queue_name"], "Monumenta.Automation.stage", stage_msg)
                port += 1

        await self.display(ctx, "Finished launching copy tasks, waiting for them to complete. This will take a while...")
        for task in tasks:
            await task

        # The play bot's tar only warns about folders it can't find, so check before touching the old data
        stage_dir = f"{self._server_dir}/0_STAGE"
        missing = [shard for source in config.STAGE_SOURCE.values() for shard in source["shards"] if not os.path.isdir(f"{stage_dir}/{shard}")]
        if missing:
            await self.display(ctx, f"ERROR: Did not receive [{' '.join(missing)}] from play! The old data in {self._server_dir} has not been changed, and its shards are still stopped.")
            await self.display(ctx, message.author.mention)
            return

        for source in config.STAGE_SOURCE.values():
            for play_name, stage_name in source.get("rename", {}).items():
                await self.run(ctx, ["mv", f"{stage_dir}/{play_name}", f"{stage_dir}/{stage_name}"])

        # Delete and re-create the 0_PREVIOUS directory
        await self.delete_in_background(ctx, f"{self._server_dir}/0_PREVIOUS")
        await self.run(ctx, f"mkdir -p {self._server_dir}/0_PREVIOUS")

        # Move the server_config directory to previous
        await self.run(ctx, f"mv {self._server_dir}/server_config {self._server_dir}/0_PREVIOUS/", ret=None, suppressStdErr=True)

        # Move the old shards themselves into previous
        await self.display(ctx, "Moving previous data to 0_PREVIOUS directories")
        tasks = []
        for shard in self._shards:
            tasks.append(asyncio.create_task(self.run(ctx, f"mv {self._shards[shard]} {self._server_dir}/0_PREVIOUS/", ret=None, suppressStdErr=True)))
        for task in tasks:
            await task

        # Move the newly sync'd shard data from 0_STAGE into where it's supposed to be, and remove 0_STAGE
        await self.display(ctx, f"Moving pulled {self._k8s.namespace} data into live folder")
        await self.run(ctx, ["bash", "-c", f"mv {self._server_dir}/0_STAGE/* {self._server_dir}"])
        await self.run(ctx, f"rmdir {self._server_dir}/0_STAGE")

        if config.COMMON_WEEKLY_UPDATE_TASKS:
            # Download the entire redis database from the play server
            # Note that this does indeed need to be after pulling play server shards
            # We were encountering situations where redis's "next available dungeon" instance scores were wrong,
            #   because a player opened a dungeon between the redis transfer and the world transfer
            await self.display(ctx, f"Stopping {self._k8s.namespace} redis...")
            await self.stop(ctx, "redis", owner=message)
            await self.cd(ctx, f"{self._server_dir}/../redis")
            await self.run(ctx, "mv -f dump.rdb dump.rdb.previous")
            await self.display(ctx, "Downloading current redis database from the play server...")
            await self.run(ctx, "redis-cli -h redis.play --rdb dump.rdb")
            await self.start(ctx, "redis", owner=message)

            # Download the mysql database from the play server
            await self.display(ctx, "Syncing with current mysql database from the play server...")
            # Don't need to be in this directory exactly, but need to be in a stable directory
            await self.cd(ctx, f"{self._server_dir}")
            await self.run(ctx, [os.path.join(_top_level, "utility_code/sync_mysql.sh"), self._k8s.namespace], displayOutput=True)

            await self.display(ctx, "Waiting for redis to load...")
            async with asyncio.timeout(600):
                # Until it has loaded everything, redis answers with an error instead of PONG
                while "PONG" not in await self.run(ctx, "redis-cli -h redis ping", ret=None, suppressStdErr=True):
                    await asyncio.sleep(5)

            await self.display(ctx, "Truncating playerdata history...")
            await self.run(ctx, [os.path.join(_top_level, "rust/bin/redis_truncate_playerdata"), 'redis://redis/', 'play', '1'], displayOutput=True)

        await self.display(ctx, "Disabling Plan and PremiumVanish...")
        await self.run(ctx, f"mv -f {self._server_dir}/server_config/plugins/Plan.jar {self._server_dir}/server_config/plugins/Plan.jar.disabled")
        await self.run(ctx, f"mv -f {self._server_dir}/server_config/plugins/PremiumVanish.jar {self._server_dir}/server_config/plugins/PremiumVanish.jar.disabled")

        await self.display(ctx, "Adjusting bungee config...")
        for shard_name, shard_path in self._shards.items():
            if not shard_name.startswith('bungee'):
                continue
            config_path = Path(shard_path) / 'config.yml'
            if not config_path.is_file():
                continue
            with open(config_path, "r", encoding="utf-8") as f:
                bungeeconfig = yaml.load(f, Loader=yaml.FullLoader)
            bungeeconfig["servers"] = {
                "dummy": {
                    "address": "127.0.0.1:65500",
                    "motd": "THIS SERVER DOES NOT EXIST",
                    "restricted": False,
                },
                "isles": {
                    "address": "isles:25566",
                    "motd": "isles",
                    "restricted": False,
                },
                "plots": {
                    "address": "plots:25566",
                    "motd": "plots",
                    "restricted": False,
                },
                "purgatory": {
                    "address": "purgatory:25566",
                    "motd": "purgatory",
                    "restricted": False,
                },
                "ring": {
                    "address": "ring:25566",
                    "motd": "ring",
                    "restricted": False,
                },
                "valley": {
                    "address": "valley:25566",
                    "motd": "valley",
                    "restricted": False,
                },
            }
            bungeeconfig["listeners"][0]["priorities"] = [
                "plots",
                "ring",
                "isles",
                "valley",
                "purgatory",
            ]
            with open(config_path, "w", encoding="utf-8") as f:
                yaml.dump(bungeeconfig, f, width=2147483647, allow_unicode=True)

        last_stage_update_path = self._persistence_path / 'last_stage_sync.json'
        with open(last_stage_update_path, 'w', encoding='utf-8') as fp:
            now = datetime.now(timezone.utc)
            stage_data = {
                "human_time": str(now),
                "unix_timestamp": now.timestamp(),
            }
            print(
                json.dumps(
                    stage_data,
                    ensure_ascii=False,
                    indent=2
                ),
                file=fp
            )

        await self.display(ctx, f"`{self._name}` server loaded with current play server data. **Please wait for any other bots to finish.**")
        await self.display(ctx, message.author.mention)

    async def stage_receive_data_task(self, ctx: discord.ext.commands.Context, port):
        """Receive stage data over a socket"""
        await self.cd(ctx, f"{self._server_dir}/0_STAGE")
        await self.run(ctx, ["bash", "-c", f"nc -dl {port} | lz4 -d | tar xf -"])
        await self.display(ctx, f"Completed receiving stage data on port {port}")

    async def stage_data_request(self, ctx: discord.ext.commands.Context, message):
        """Send stage data over a socket"""
        shards_str = " ".join(message["shards"])
        await self.display(ctx, f"Got stage request for shards:\n> {shards_str}")
        await self.cd(ctx, f"{self._server_dir}")
        await self.run(ctx, ["bash", "-c", f"tar cf - --exclude='*/plugins/CoreProtect/database.db*' {shards_str} | lz4 | nc -N {message['address']} {message['port']}"])
        await self.display(ctx, "Completed sending stage data")

    async def action_update_items(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''
Updates one or more items in all loot tables

Usage:
    {cmdPrefix}update item /setblock 1217 3 2720 minecraft:chest{Items:[...]}
    Or if too long for a discord message:
    {cmdPrefix}update item
    <.txt file attachment starting with /setblock ...>

Easiest way to get this is putting an item in a chest, and looking at that chest and pressing f3+i
    '''

        commandArgs = message.content[len(config.PREFIX):].strip()
        temppath = tempfile.mktemp()
        if message.attachments:
            # Save first attachment as text file at the temppath
            attachment = message.attachments[0]
            attachment_url_parsed = urlparse(attachment.url)
            if not attachment_url_parsed.path.endswith(".txt"):
                await self.display(ctx, f"setblock chest argument must be a .txt file, got {attachment_url_parsed.path}")
                return

            await attachment.save(temppath)
        else:
            # Save any text arguments to the text file at the temppath
            if len(commandArgs) < len(cmd) + 5:
                await self.display(ctx, "setblock chest argument required")
                return
            if '{' not in commandArgs:
                await self.display(ctx, "Arguments should be of the form /setblock ~ ~ ~ minecraft:chest{Items:[...]}")
                return
            with open(temppath, "w", encoding="utf-8") as fp:
                fp.write(commandArgs)

        userfoldername = re.sub('[^a-z0-9]', '', message.author.name.lower()) + str(message.id)
        userfolderpath = os.path.join("/tmp", userfoldername)
        await self.run(ctx, ["mkdir", userfolderpath])
        await self.run(ctx, [os.path.join(_top_level, "utility_code/bulk_update_loottables.py"), "--output-dir", userfolderpath, temppath], displayOutput=True)
        files = [f for f in os.listdir(userfolderpath) if os.path.isfile(os.path.join(userfolderpath, f))]
        if len(files) > 0:
            await self.cd(ctx, "/tmp")
            for fname in files:
                await self.send_with_retry(ctx, fname, file=discord.File(os.path.join(userfolderpath, fname)))
            if len(files) > 1:
                await self.run(ctx, f"zip -r {userfoldername}.zip {userfoldername}")
                await self.send_with_retry(ctx, "Zip file containing all loot tables generated by this run:", file=discord.File(os.path.join("/tmp", f"{userfoldername}.zip")))

        await self.display(ctx, message.author.mention)

    async def action_gen_server_config(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Generates server configuration (symlinks, config files) for one or more shards
Syntax:
`{cmdPrefix}gen server config valley isles orange`
`{cmdPrefix}gen server config --force valley isles orange`'''

        commandArgs = message.content[len(config.PREFIX + cmd)+1:].split()

        gen_shards = []
        for shard in self._shards:
            if shard in commandArgs:
                gen_shards.append(shard)

        if not gen_shards:
            await self.display(ctx, "Nothing to do")
            return

        flags = []
        if config.K8S_NAMESPACE != "build":
            flags.append("--play")
        if "--force" in commandArgs:
            flags.append("--force")

        await self.display(ctx, f"Generating server config for [{' '.join(gen_shards)}]")
        await self.cd(ctx, self._server_dir)
        await self.run(ctx, [os.path.join(_top_level, "utility_code/gen_server_config.py")] + flags + gen_shards, displayOutput=True)
        await self.display(ctx, message.author.mention)

    async def action_run_replacements(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Runs item and mob replacements on a given shard
Syntax:
`{cmdPrefix}run replacements shard valley isles orange`'''

        commandArgs = message.content[len(config.PREFIX + cmd)+1:].split()

        replace_shards = []
        for shard in self._shards:
            if shard in commandArgs:
                replace_shards.append(shard)

        do_prune = False
        if "--prune" in commandArgs:
            do_prune = True

        for token in commandArgs:
            if token in ["structures", "schematics"]:
                replace_shards.append("structures")

        if not replace_shards:
            await self.display(ctx, "Nothing to do")
            return

        await self.run_replacements_internal(ctx, replace_shards, mention=message.author.mention, do_prune=do_prune, owner=message)

    async def run_replacements_internal(self, ctx: discord.ext.commands.Context, replace_shards, mention=None, do_prune=False, owner=None):
        """Run replacements on the given shards"""
        await self.display(ctx, f"Replacing both mobs AND items on [{' '.join(replace_shards)}]")

        for shard in replace_shards:
            if shard == "structures":
                await self.replace_structures(ctx)
            else:
                await self.stop(ctx, shard, owner=owner)
                await self.replace_stopped_shard(ctx, shard, do_prune=do_prune)
                await self.start(ctx, shard, owner=owner)

        if mention is not None:
            await self.display(ctx, mention)

    async def replace_structures(self, ctx: discord.ext.commands.Context):
        """Backs up the structures folder of the data repo, then runs item and mob replacements on it"""
        base_backup_name = f"/home/epic/0_OLD_BACKUPS/0_AUTOMATED_REPLACEMENTS/structures_pre_entity_loot_updates_{datestr()}"

        await self.display(ctx, "Running replacements on structures")
        await self.cd(ctx, "/home/epic/project_epic/server_config/data")
        await self.run(ctx, ["tar", "-I", "pigz --best", "-cf", f"{base_backup_name}.tgz", "structures"])
        await self.cd(ctx, "/home/epic/project_epic/server_config/data")
        await self.run(ctx, os.path.join(_top_level, f"utility_code/replace_items.py -j {config.CPU_COUNT} --schematics structures --structures generated"))
        await self.cd(ctx, "/home/epic/project_epic/server_config/data")
        await self.run(ctx, os.path.join(_top_level, f"utility_code/replace_mobs.py -j {config.CPU_COUNT} --schematics structures --structures generated --library-of-souls /home/epic/project_epic/server_config/data/plugins/all/LibraryOfSouls/souls_database.json --logfile {base_backup_name}_mobs.yml"), displayOutput=True)

    async def replace_stopped_shard(self, ctx: discord.ext.commands.Context, shard, do_prune=False):
        """Backs up a shard, then runs item and mob replacements on it, pruning empty regions and chunks first if do_prune

The shard must already be stopped; the caller starts it again"""
        base_backup_name = f"/home/epic/0_OLD_BACKUPS/0_AUTOMATED_REPLACEMENTS/{shard}_pre_entity_loot_updates_{datestr()}"

        if do_prune:
            await self.display(ctx, f"Running replacements and pruning world regions on shard {shard}")
        else:
            await self.display(ctx, f"Running replacements on shard {shard}")
        await self.cd(ctx, os.path.dirname(self._shards[shard].rstrip('/'))) # One level up
        await self.run(ctx, ["tar", f"--exclude={shard}/logs", f"--exclude={shard}/plugins", f"--exclude={shard}/cache", "-I", "pigz --best", "-cf", f"{base_backup_name}.tgz", shard])
        if do_prune:
            await self.cd(ctx, os.path.dirname(self._shards[shard].rstrip('/'))) # One level up
            await self.run(ctx, os.path.join(_top_level, f"utility_code/prune_empty_regions.py {shard}"))
            await self.cd(ctx, os.path.dirname(self._shards[shard].rstrip('/'))) # One level up - change again in case something else changed bot's directory
            await self.run(ctx, os.path.join(_top_level, f"utility_code/prune_empty_chunks.py -j {config.CPU_COUNT} {shard}"))
        await self.cd(ctx, os.path.dirname(self._shards[shard].rstrip('/'))) # One level up
        await self.run(ctx, os.path.join(_top_level, f"utility_code/replace_items.py -j {config.CPU_COUNT} --worlds {shard}"))
        await self.cd(ctx, os.path.dirname(self._shards[shard].rstrip('/'))) # One level up
        await self.run(ctx, os.path.join(_top_level, f"utility_code/replace_mobs.py -j {config.CPU_COUNT} --worlds {shard} --library-of-souls /home/epic/project_epic/server_config/data/plugins/all/LibraryOfSouls/souls_database.json --logfile {base_backup_name}_mobs.yml"), displayOutput=True)

    async def action_find_loot_problems(self, ctx: discord.ext.commands.Context, _, __: discord.Message):
        '''Finds loot table problems
- Lists containers in dungeons that are missing loot tables.
- TODO: Add more!
'''
        await self.display(ctx, "Checking for loot table problems...")
        await self.display(ctx, "Checking for missing dungeon loot tables...")
        await self.run(ctx, os.path.join(_top_level, "utility_code/dungeon_find_lootless.py"), 0, displayOutput=True)

    async def action_get_commands(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Scans all command blocks in one or more worlds and returns a JSON file with their information
Syntax:
`{cmdPrefix}get commands valley isles orange ...`'''

        commandArgs = message.content[len(config.PREFIX + cmd)+1:].split()

        scan_shards = []
        for shard in self._shards:
            if shard in commandArgs:
                scan_shards.append(shard)

        if not scan_shards:
            await self.display(ctx, "Nothing to do")
            return

        await self.display(ctx, f"Getting command blocks on [{' '.join(scan_shards)}]")

        for shard in scan_shards:

            await self.display(ctx, f"Scanning for command blocks on shard {shard}")
            scan_results = tempfile.mktemp()
            await self.cd(ctx, self._shards[shard])
            await self.run(ctx, os.path.join(_top_level, f"utility_code/command_block_update_tool.py --output {scan_results} Project_Epic-{shard} "), displayOutput=True)
            await self.run(ctx, f"mv -f {scan_results} /tmp/{shard}.json")
            await self.send_with_retry(ctx, f"{shard} commands:", file=discord.File(f'/tmp/{shard}.json'))

        await self.display(ctx, message.author.mention)

    async def action_list_world_loot(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Lists all loot tables and items in a world, with optional coordinates
Syntax:
{cmdPrefix}list world loot dungeon
{cmdPrefix}list world loot dungeon 512 0 0 1023 255 511'''

        commandArgs = message.content[len(config.PREFIX + cmd)+1:].split()

        if len(commandArgs) == 0:
            await self.help_internal(ctx, ["list world loot"], message.author)
            return

        shard = commandArgs[0]
        if shard not in self._shards:
            await self.display(ctx, f"The shard {shard} is not known by this bot.")
            return

        await self.display(ctx, "Looking for loot...")

        await self.run(ctx, os.path.join(_top_level, f"utility_code/list_world_loot.py {self._shards[shard]}/Project_Epic-{shard}" + "".join([" " + x for x in commandArgs[1:]])), displayOutput=True)

        await self.display(ctx, message.author.mention)

    async def action_gen_demo_release(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Generates a demo release zip with the specified version
Syntax:
`{cmdPrefix}generate demo release <version>`'''

        commandArgs = message.content[len(config.PREFIX + cmd)+1:]
        version = "".join([i if re.match(r'[0-9\.]', i) else '' for i in commandArgs])

        if not version:
            await self.display(ctx, "Version must be specified and can contain only numbers and periods")
            await self.display(ctx, message.author.mention)
            return

        # Test if this version already exists
        try:
            await self.run(ctx, ["test", "!", "-f", f"/home/epic/4_SHARED/monumenta_demo/Monumenta Demo - The Halls of Wind and Blood V{version}.zip"])
        except Exception:
            await self.display(ctx, f"Demo release V{version} already exists!")
            return

        await self.display(ctx, f"Generating demo release version V{version}...")

        await self.stop(ctx, "white-demo", owner=message)

        # Clean up the working directory for testing/etc
        await self.cd(ctx, "/home/epic/project_epic/Monumenta Demo - The Halls of Wind and Blood")
        await self.run(ctx, "rm -rf banned-ips.json banned-players.json command_registration.json whitelist.json usercache.json version_history.json cache logs plugins/ChestSort/playerdata Monumenta-White-Demo/advancements Monumenta-White-Demo/playerdata Monumenta-White-Demo/stats Monumenta-White-Demo/DIM-1 Monumenta-White-Demo/DIM1 Monumenta-White-Demo/data")

        # Make a copy of the demo
        await self.fast_delete(ctx, "/home/epic/5_SCRATCH/tmpdemo")
        await self.run(ctx, "mkdir -p /home/epic/5_SCRATCH/tmpdemo")
        await self.cd(ctx, "/home/epic/5_SCRATCH/tmpdemo")
        await self.fast_copy(ctx, "/home/epic/project_epic/Monumenta Demo - The Halls of Wind and Blood", "./")

        # Turn off the whitelist, set it to normal mode, and delete the ops file
        await self.cd(ctx, "Monumenta Demo - The Halls of Wind and Blood")
        await self.run(ctx, "perl -p -i -e s|^enforce-whitelist.*$|enforce-whitelist=false|g server.properties")
        await self.run(ctx, "perl -p -i -e s|^white-list.*$|white-list=false|g server.properties")
        await self.run(ctx, "perl -p -i -e s|^difficulty.*$|difficulty=2|g server.properties")
        await self.run(ctx, "rm -f ops.json")

        # Package up the release
        await self.cd(ctx, "/home/epic/5_SCRATCH/tmpdemo")
        await self.run(ctx, ["zip", "-rq", f"/home/epic/4_SHARED/monumenta_demo/Monumenta Demo - The Halls of Wind and Blood V{version}.zip", "Monumenta Demo - The Halls of Wind and Blood"])
        await self.fast_delete(ctx, "Monumenta Demo - The Halls of Wind and Blood")

        await self.start(ctx, "white-demo", owner=message)

        await self.display(ctx, f"Demo release version V{version} generated successfully")
        await self.display(ctx, message.author.mention)

    async def action_broadcastcommand(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Sends a command to all shards and proxy instances
Syntax:
`{cmdPrefix}broadcastcommand <command>`'''
        commandArgs = message.content[len(config.PREFIX + "broadcastcommand")+1:].strip()
        if commandArgs.startswith("/"):
            commandArgs = commandArgs[1:]

        await self.display(ctx, f"Broadcasting command {commandArgs!r} to all servers")
        await self.broadcast_command(commandArgs, server_type=None)

    async def action_broadcastbungeecommand(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Sends a command to all bungeecord instances
Syntax:
`{cmdPrefix}broadcastbungeecommand <command>`'''
        commandArgs = message.content[len(config.PREFIX + cmd)+1:].strip()
        if commandArgs.startswith("/"):
            commandArgs = commandArgs[1:]

        await self.display(ctx, f"Broadcasting command {commandArgs!r} to all bungee servers")
        await self.broadcast_command(commandArgs, server_type="bungee")

    async def action_broadcastminecraftcommand(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Sends a command to all minecraft instances
Syntax:
`{cmdPrefix}broadcastminecraftcommand <command>`'''
        commandArgs = message.content[len(config.PREFIX + cmd)+1:].strip()
        if commandArgs.startswith("/"):
            commandArgs = commandArgs[1:]

        await self.display(ctx, f"Broadcasting command {commandArgs!r} to all minecraft servers")
        await self.broadcast_command(commandArgs)

    async def action_broadcastproxycommand(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Sends a command to all proxy instances
Syntax:
`{cmdPrefix}broadcastproxycommand <command>`'''
        commandArgs = message.content[len(config.PREFIX + cmd)+1:].strip()
        if commandArgs.startswith("/"):
            commandArgs = commandArgs[1:]

        await self.display(ctx, f"Broadcasting command {commandArgs!r} to all proxy servers")
        await self.broadcast_command(commandArgs, server_type="proxy")


    async def action_deop(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Revokes operator status on a player on all shards
Syntax:
`{cmdPrefix}op <player>`'''
        playerArg = message.content[len(config.PREFIX + cmd)+1:].strip()
        commandArgs = "deop " + playerArg

        await self.display(ctx, f"Broadcasting command {commandArgs!r} to all servers")
        await self.broadcast_command(commandArgs, server_type=None)


    async def action_op(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Gives operator status to a player on all shards
Syntax:
`{cmdPrefix}op <player>`'''
        playerArg = message.content[len(config.PREFIX + cmd)+1:].strip()
        commandArgs = "op " + playerArg

        await self.display(ctx, f"Broadcasting command {commandArgs!r} to all servers")
        await self.broadcast_command(commandArgs, server_type=None)


    async def action_sendcommand(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Sends a command to running shards or proxies on any host
Shards on other hosts are left out until they have finished starting
Syntax:
`{cmdPrefix}sendcommand <shard> <command>`
Examples:
`{cmdPrefix}sendcommand ring-2 restart-empty`
`{cmdPrefix}sendcommand valley.* rq`'''
        commandArgParts = message.content[len(config.PREFIX + cmd)+1:].strip().split(maxsplit=1)
        if len(commandArgParts) < 2:
            await self.display(ctx, "You need to specify a shard to send your command to.")
            return
        shard_re_str, shard_cmd = commandArgParts

        try:
            shard_re = re.compile(shard_re_str)
        except re.error as re_ex:
            await self.display(ctx, "Invalid regular expression for the shards you wish to send to:")
            if re_ex.pos is None:
                await self.display_verbatim(ctx, str(re_ex) + ":\n"
                    + shard_re_str
                )
            else:
                await self.display_verbatim(ctx, str(re_ex) + ":\n"
                    + shard_re_str + "\n"
                    + " " * re_ex.pos + "^"
                )
            return

        shards = sorted(shard for shard in await self._running_shards() if shard_re.fullmatch(shard))
        if not shards:
            await self.display(ctx, f"No running shards match `{shard_re_str}`")
            return

        if shard_cmd.startswith("/"):
            shard_cmd = shard_cmd[1:]

        await self.display(ctx, f"Broadcasting command {shard_cmd!r} to {shards!r}")
        for shard in shards:
            await self.broadcast_command(shard_cmd, server_type=None, shard=shard)
        await self.display(ctx, "Done!")

    def _minecraft_heartbeats(self):
        """The latest heartbeat data of each shard on any host, without proxies"""
        return {name: heartbeat for name, heartbeat in self._socket.remote_heartbeats(max_age_seconds=10).items()
                if heartbeat.get("server-type", "minecraft") == "minecraft"}

    async def action_shard_health(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Shows how busy shards are, the busiest first
Syntax:
`{cmdPrefix}shard health [shards]`
Examples:
`{cmdPrefix}shard health`
`{cmdPrefix}shard health valley*`
Tick is how much of the 50 ms per tick was used over the last 5 seconds. A shard at 100% is lagging.
One long tick in between barely shows. To catch those, use `{cmdPrefix}profile` with --slow-ticks.
Free memory goes down until the next garbage collection, so a low value alone isn't a problem.
Shards that haven't sent a heartbeat for 10 seconds are left out. They are stopped, starting or frozen.'''
        patterns = message.content[len(config.PREFIX + cmd):].split() or ["*"]
        heartbeats = self._minecraft_heartbeats()
        players = self._socket.remote_player_counts() or {}

        rows = []
        for shard in matching_shards(patterns, set(heartbeats)):
            health_data = heartbeats[shard].get("shard_health")
            if health_data is None:
                continue
            health = ShardHealth(health_data)
            rows.append((1.0 - health.tick_health(), health.memory_health(), shard))
        if not rows:
            await self.display(ctx, "No matching shards are sending heartbeats")
            return

        name_width = max(len(shard) for _, _, shard in rows)
        lines = [f"{'shard':<{name_width}}  tick  free memory  players"]
        for tick_used, memory_free, shard in sorted(rows, key=lambda row: (-row[0], row[2])):
            lines.append(f"{shard:<{name_width}}  {tick_used:>4.0%}  {memory_free:>11.0%}  {players.get(shard, 0):>7}")
        await self.display_verbatim(ctx, "\n".join(lines))

    async def _send_spark_command(self, ctx: discord.ext.commands.Context, shard, spark_command):
        """Runs a spark command on one shard. Returns False if the shard can't run it now"""
        if shard not in self._minecraft_heartbeats():
            await self.display(ctx, f"`{shard}` isn't a shard that is sending heartbeats")
            return False
        # A shard that goes down now shouldn't run this when it comes back
        await self.broadcast_command(f"spark {spark_command}", shard=shard, ttl_seconds=10)
        return True

    async def action_profile(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Records a spark profile of a shard, and posts the file when it is done
Syntax:
`{cmdPrefix}profile <shard> [--minutes <1-30>] [--slow-ticks <ms> | --garbage]`
Examples:
`{cmdPrefix}profile valley`
`{cmdPrefix}profile valley-2 --minutes 10 --slow-ticks 100`
`{cmdPrefix}profile valley --garbage`
Records 5 minutes unless told otherwise. --slow-ticks only keeps ticks that took longer than that.
--garbage records which code uses up memory. The shard pauses to clean up whenever memory runs full, so less garbage means fewer pauses.
Does nothing if a profiler that somebody started is already running on that shard.
To look at the file, open https://spark.lucko.me/ and drop it there.'''
        parser = CommandArgumentParser(f"{config.PREFIX}{cmd}")
        parser.add_argument("shard")
        parser.add_argument("--minutes", type=int, default=5, metavar="<1-30>")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--slow-ticks", type=int, metavar="<ms>")
        mode.add_argument("--garbage", action="store_true")
        try:
            args = parser.parse_text(message.content[len(config.PREFIX + cmd):])
            if not 1 <= args.minutes <= 30:
                parser.error("--minutes has to be from 1 to 30")
            if args.slow_ticks is not None and args.slow_ticks < 1:
                parser.error("--slow-ticks has to be at least 1")
        except CommandArgumentError as ex:
            await self.display(ctx, str(ex))
            return

        # Each bot profiles the shards on its own host, where it can read the file. A bot with no shards in its config takes any.
        if self._shards and args.shard not in self._shards:
            await self.display(ctx, "No specified shards on this server.")
            return

        # The file's name doesn't say which shard it is from, but the comment is saved in it
        comment = f"{args.shard}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
        spark_command = f"profiler start --timeout {args.minutes * 60} --save-to-file --comment {comment}"
        if args.garbage:
            # No --interval, as spark takes it as bytes here
            spark_command += " --alloc"
        else:
            # Spark's default of a sample every 4 ms keeps hitting the same moments of a 50 ms tick, so short tasks are counted far too much or not at all
            spark_command += " --interval 3.7"
        if args.slow_ticks is not None:
            spark_command += f" --only-ticks-over {args.slow_ticks}"
        if not await self._send_spark_command(ctx, args.shard, spark_command):
            return
        await self.display(ctx, f"Asked `{args.shard}` for a {args.minutes} minute {'garbage ' if args.garbage else ''}profile with the comment `{comment}`")

        spark_folder = Path("/home/epic/5_SCRATCH/spark")
        if not spark_folder.is_dir():
            return
        await asyncio.sleep(args.minutes * 60)
        profile = await self._find_spark_profile(spark_folder, comment)
        if profile is None:
            await self.display(ctx, f"{message.author.mention} `{args.shard}` didn't save the profile `{comment}`."
                               " A profiler may have been running already, or the shard restarted.")
            return
        try:
            await self.send_with_retry(ctx, f"{message.author.mention} Profile of `{args.shard}`, open it on <https://spark.lucko.me/>", file=discord.File(profile))
        except discord.HTTPException as ex:
            await self.display(ctx, f"{message.author.mention} Couldn't post the profile, it is saved as {profile}: {ex}")

    async def _find_spark_profile(self, folder, comment):
        """Waits up to a minute for spark to save the profile with this comment. Returns None if it doesn't"""
        for _ in range(12):
            await asyncio.sleep(5)
            for path in folder.glob("*.sparkprofile"):
                # The comment is stored as plain text
                if time.time() - path.stat().st_mtime < 120 and comment.encode() in path.read_bytes():
                    # Spark may still be writing the file
                    await asyncio.sleep(5)
                    return path
        return None

    async def action_heapdump(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Dumps the memory of a shard with spark. **The shard freezes until the dump is written**
Syntax:
`{cmdPrefix}heapdump <shard>`
The heap logger analyzes the dump and reports leaks to the exception tracker.'''
        parser = CommandArgumentParser(f"{config.PREFIX}{cmd}")
        parser.add_argument("shard")
        try:
            args = parser.parse_text(message.content[len(config.PREFIX + cmd):])
        except CommandArgumentError as ex:
            await self.display(ctx, str(ex))
            return

        if await self._send_spark_command(ctx, args.shard, "heapdump"):
            await self.display(ctx, f"Asked `{args.shard}` for a heap dump")


    async def action_update_avatar(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        """Updates the avatar of the bot.
Usage:
{cmdPrefix}update avatar /home/epic/4_SHARED/bot_avatars/example.png
"""

        avatar_path_str = message.content[len(config.PREFIX + cmd) + 1:]
        avatar_path = Path(avatar_path_str)
        await self.display(ctx, f"Attempting to set avatar `{avatar_path_str}`")
        if not avatar_path.is_file():
            await self.display(ctx, "File not found.")
            test_path = avatar_path.parent
            limit = 5
            while test_path != test_path.parent:
                limit -= 1
                if limit < 0:
                    break
                if not test_path.is_dir():
                    await self.display(ctx, f"- Could not find folder `{test_path!s}`")
                    test_path = test_path.parent
                    continue
                break
            if limit < 0:
                await self.display(ctx, "Refusing to search any higher up.")
                return
            await self.display(ctx, f"Did find `{test_path}` at least, which contains:")
            await self.display_verbatim(ctx, f'{[item.name for item in test_path.iterdir()]}')

            return
        if not avatar_path_str.endswith('.png') and not avatar_path_str.endswith('.jpg'):
            await self.display(ctx, "Only png and jpg files are supported.")
            return

        try:
            await self._internal_update_avatar(avatar_path)
            await self.display(ctx, "Success")
        except Exception as ex:
            await self.display(ctx, str(ex))
            await self.display_verbatim(ctx, traceback.format_exc())

    async def check_updated_avatar(self):
        """Checks if avatar.png and last_set_avatar.png differ, and if so, use avatar.png"""
        previous_path = self._persistence_path / 'last_set_avatar.png'
        current_path = self._persistence_path / 'avatar.png'

        if not current_path.is_file():
            return

        if (
                not previous_path.is_file()
                or current_path.stat().st_size != previous_path.stat().st_size
        ):
            try:
                await self._internal_update_avatar(current_path)
            except Exception:
                pass
            return

        if current_path.read_bytes() != previous_path.read_bytes():
            try:
                await self._internal_update_avatar(current_path)
            except Exception:
                pass

    async def _internal_update_avatar(self, avatar_path: Path):
        """Internal code to update the bot's avatar, raising an exception on failure"""

        PNG_HEADER = b'\x89\x50\x4e\x47\x0d\x0a\x1a\x0a'
        JPG_HEADER = b'\xff\xd8\xff'

        if not avatar_path.is_file():
            raise Exception(f'Could not find {avatar_path}')

        try:
            file_contents = avatar_path.read_bytes()
        except Exception as ex:
            raise Exception(f'Could not read {avatar_path}') from ex

        if not file_contents.startswith(PNG_HEADER) and not file_contents.startswith(JPG_HEADER):
            raise Exception(f'Avatar file must be a real png or jpg file: {avatar_path}')

        user = self._bot.user
        if user is None:
            raise Exception('Bot has no user object; is it not signed in?')

        try:
            await user.edit(avatar=file_contents)
        except Exception as ex:
            raise Exception('Failed to change avatar; check https://discordpy.readthedocs.io/en/stable/api.html#discord.ClientUser.edit') from ex

        try:
            # Set current and previous bot image files
            previous_path = self._persistence_path / 'last_set_avatar.png'
            previous_path.write_bytes(file_contents)
            current_path = self._persistence_path / 'avatar.png'
            current_path.write_bytes(file_contents)
        except Exception:
            # Any errors in this block are non-critical
            pass

    @staticmethod
    def preprocess_time_description(time_description):
        """Allows for more natuarl date descriptions for the date command"""
        for ignored_prefix in (
                'in ',
                'after ',
                'at ',
        ):
            if time_description.startswith(ignored_prefix):
                time_description = time_description[len(ignored_prefix):]

        for ignored_suffix in (
                ' later',
        ):
            if time_description.endswith(ignored_suffix):
                time_description = time_description[:-len(ignored_suffix)]

        return time_description

    async def time_from_description(self, ctx: discord.ext.commands.Context, time_description):
        '''Gets a DateTime from a time description'''
        time_description = self.preprocess_time_description(time_description)
        unix_timestamp = int(await self.run(ctx, ["date", "-u", "--date", time_description, "+%s"]))
        tz = timezone.utc
        return datetime.fromtimestamp(unix_timestamp, tz)

    async def action_get_timestamp(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Converts a human readable time to a Discord timestamp

The input format is very flexible, using the Linux date command set to UTC. For instance:
"5 minutes" - 5 minutes from now
"yesterday" - midnight yesterday, UTC
"10:35 PM EST"
"5:00 PM Friday" - when a new week begins (for dungeons etc, as of March 3rd, 2023)
"8:00 PM Thursday +2 weeks" - 3 weekly updates from now

And the first message on the developer server is:
"5:15 PM May 28 2016 EDT", "May 28 5:15 PM EDT 2016", or a number of variations on this
'''

        time_description = message.content[len(config.PREFIX + cmd) + 1:].strip()
        time_description = self.preprocess_time_description(time_description)

        if len(time_description) == 0:
            await self.help_internal(ctx, ["get timestamp"], message.author)
            return

        selected_time = await self.time_from_description(ctx, time_description)

        def get_output_line(timestamp, fmt):
            '''Internal method to show timestamp code and its result'''
            code = get_discord_timestamp(timestamp, fmt)
            return f'\n`{code}`: {code}'

        output_message = f"**{time_description}:**"
        output_message += get_output_line(selected_time, "")
        for fmt_char in 'tTdDfFR':
            output_message += get_output_line(selected_time, f":{fmt_char}")

        await self.display(ctx, output_message)

    RE_REMINDER_ARGS = re.compile(
        r'(me|@[a-z0-9_.]{2,32}|@.{3,32}#[0-9]{4}|\<@\d{1,32}\>|`@[a-z0-9_.]{2,32}`|`@.{3,32}#[0-9]{4}`|`\<@\d{1,32}\>`)\s\"((?:[^\\\"]+|\\.)+)\"\s(.*)',
        flags=re.DOTALL
    )
    RE_REMINDER_FILE_NAME = re.compile(r'(-?[0-9]+)_([0-9a-fA-F-]+).json')
    REMINDER_ERRORS_REPORTED = set()

    async def action_remind(self, ctx: discord.ext.commands.Context, cmd, message: discord.Message):
        '''Sets a reminder

Examples:
~remind me "in 3 seconds" Do the stuff!
~remind @nicknackgus "5 PM tomorrow EST" Play the thing!
~remind `@nicknackgus` "8:20 PM EST" Delayed surprise ping!

See `~help get timestamp` for valid time formats
'''

        # Parse args
        if cmd.endswith(' me'):
            cmd = cmd[:-3]

        arg_string = message.content[len(config.PREFIX + cmd) + 1:].strip()
        args_match = self.RE_REMINDER_ARGS.fullmatch(arg_string)
        if not args_match:
            await self.help_internal(ctx, ["remind"], message.author)
            return

        mention = args_match[1]
        escaped_time_description = args_match[2]
        reminder = args_match[3]

        if mention.startswith('`') and mention.endswith('`'):
            mention = mention[1:-1]
        if mention == "me":
            mention = message.author.mention

        # Find ping target
        target_member = None
        if mention.startswith('@'):
            has_discriminator = '#' in mention
            for member in message.channel.members:
                if has_discriminator:
                    member_mention = f"@{member.name}#{member.discriminator}"
                else:
                    member_mention = f"@{member.name}"
                if member_mention == mention:
                    mention = f"<@{member.id}>"
                    target_member = member
                    break
        else:
            for member in message.channel.members:
                if mention == f"<@{member.id}>":
                    target_member = member
                    break

        if target_member is None:
            await self.display(ctx, f"`{mention}` won't ping anyone in this channel.")
            return

        # Parse time
        time_description = decode_escapes(escaped_time_description)

        selected_time = await self.time_from_description(ctx, time_description)
        selected_unix_time = selected_time.timestamp()
        discord_timestamp = get_discord_timestamp(selected_time, ":R")

        # Sanity check - ignore past events
        remaining_seconds = (selected_time - datetime.now(timezone.utc)) / timedelta(seconds=1)
        if remaining_seconds <= 0.0:
            await self.display(ctx, f"Can't set a reminder {discord_timestamp} in the past!")
            return

        # Handle persistence
        reminder_id = uuid.uuid4()
        reminder_data = {
            "id": str(reminder_id),
            "author": message.author.id,
            "target": target_member.id,
            "channel_id": message.channel.id,
            "request_message_id": message.id,
            "reminder_time": selected_unix_time,
            "reminder_message": reminder,
        }

        reminder_filename = f'{int(selected_unix_time)}_{reminder_id}.json'
        reminders_path = (self._persistence_path / 'reminders').expanduser().resolve()
        reminders_path.mkdir(mode=0o775, parents=True, exist_ok=True)
        reminder_path = reminders_path / reminder_filename

        with open(reminder_path, 'w', encoding='utf-8') as fp:
            print(
                json.dumps(
                    reminder_data,
                    ensure_ascii=False,
                    indent=2,
                    separators=(',', ': ')
                ),
                file=fp
            )

        # Send confirmation
        await self.display(ctx, f"Ok, {discord_timestamp} I'll send `@{target_member.name}` this message:")
        await self.display_verbatim(ctx, reminder, text_format="md")


    def sort_reminder_files_key(self, file_name):
        """Simple sort key for reminder files; allows aborting early"""

        reminder_file_match = self.RE_REMINDER_FILE_NAME.fullmatch(file_name.name)
        if not reminder_file_match:
            return math.inf

        return int(reminder_file_match[1])


    async def reminders_tick(self):
        """Displays scheduled reminders"""

        now = datetime.now(timezone.utc)
        now_unix_timestamp = int(now.timestamp())

        # Get list of reminder files
        reminders_path = (self._persistence_path / 'reminders').expanduser().resolve()

        if not reminders_path.is_dir():
            return

        for reminder_file in sorted(reminders_path.iterdir(), key=self.sort_reminder_files_key):
            if reminder_file.name in self.REMINDER_ERRORS_REPORTED:
                continue

            reminder_file_match = self.RE_REMINDER_FILE_NAME.fullmatch(reminder_file.name)
            if not reminder_file_match:
                continue

            # Ignore reminders that haven't happened yet
            reminder_unix_timestamp = int(reminder_file_match[1])
            if reminder_unix_timestamp >= now_unix_timestamp:
                break

            try:
                # Get reminder data (if possible, otherwise skip)
                reminder_data = None
                with open(reminder_file, 'r', encoding='utf-8-sig') as fp:
                    reminder_data = json.load(fp)

                # Parse required data
                author_id = reminder_data["author"]
                target_id = reminder_data["target"]
                channel_id = reminder_data["channel_id"]
                request_message_id = reminder_data["request_message_id"]
                reminder_message = reminder_data["reminder_message"]

                # Get the request message
                channel = self._bot.get_channel(channel_id)
                message = None
                try:
                    message = await channel.fetch_message(request_message_id)
                except discord.errors.NotFound:
                    # Assume it's cancelled and delete the reminder file
                    reminder_file.unlink(missing_ok=True)
                    continue
                message_link = message.jump_url

                # Get the author and target
                author = None
                target = None
                for member in message.channel.members:
                    if member.id == author_id:
                        author = member
                    if member.id == target_id:
                        target = member
                    if author is not None and target is not None:
                        break

                if target is None:
                    # Target user is not in the channel anymore - delete reminder file
                    reminder_file.unlink(missing_ok=True)
                    continue

                # Ping
                if author_id == target_id:
                    await self.display(channel, f'{target.mention} - you have a reminder from yourself: {message_link}')
                else:
                    await self.display(channel, f'{target.mention} - you have a reminder from {author.mention}: {message_link}')
                await self.display(channel, reminder_message)

                # Delete reminder file
                reminder_file.unlink(missing_ok=True)

            except Exception:
                self.REMINDER_ERRORS_REPORTED.add(reminder_file.name)
                logger.warning('Error handling reminder file: %s', reminder_file)
                logger.warning(traceback.format_exc())
                continue
