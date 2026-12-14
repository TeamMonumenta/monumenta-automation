#!/usr/bin/env python3
"""Per-player first join, last join, last seen and playtime from an export of Plan's database.

Plan keeps one row per player in plan_users and one per session per shard in plan_sessions (the
proxy stores none). Sessions on two shards can overlap around a transfer, so playtime is the length
of the union of a player's sessions, not their sum. AFK time is counted.

Sessions still open are only stored when the player leaves, so export after Plan's last clean
shutdown. Export the two tables as tab-separated text, and the row counts to check them against:

    kubectl -n play exec deploy/mysql -- sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -B plan \\
        -e "SELECT id, uuid, registered, name FROM plan_users"; sleep 30' > plan_users.tsv
    kubectl -n play exec deploy/mysql -- sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -B --quick plan \\
        -e "SELECT user_id, session_start, session_end FROM plan_sessions ORDER BY user_id, session_start"; sleep 30' \\
        > plan_sessions.tsv
    kubectl -n play exec deploy/mysql -- sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -B plan \\
        -e "SELECT (SELECT COUNT(*) FROM plan_users), (SELECT COUNT(*) FROM plan_sessions)"'

The script prints how many rows it read; they must equal the two counts, or the export was cut
short. (kubectl exec can drop the end of the output when the command exits; the sleep lets it drain.) Plan's times are milliseconds since the epoch; everything written here is in seconds.

Plan takes `registered` from the server's first-played time where it can, so it can predate Plan
itself; values before --earliest (or 0) are ignored and counted.

Outputs, any combination:
    --json FILE       every player: name, first_seen, last_join, last_seen, playtime
    --sql FILE        INSERTs for the PlayerDates table (player_uuid, start_date, last_join_date)
    --stats-dir DIR   raise minecraft:play_time (ticks) in stats files <uuid>.json to Plan's
                      playtime where Plan's is higher, and create a file holding only that for
                      players with playtime and no file; files are rewritten in place. Meant for
                      the merged, network-wide stats, not a running shard's own stats folder
"""

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone

LONG_SESSION_MS = 48 * 3600 * 1000


def read_tsv(path, columns):
    """Yields rows of a `mariadb -B` export as lists of strings, after checking the header line."""
    with open(path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        if header != columns:
            sys.exit(f"{path}: expected the header {columns}, got {header}")
        for line_number, line in enumerate(f, start=2):
            line = line.rstrip("\n")
            if not line:
                continue
            yield line_number, line.split("\t")


def read_users(path, earliest):
    """Plan's user ids mapped to uuid, name and registration time (None if implausible)."""
    users = {}
    implausible = 0
    for line_number, row in read_tsv(path, ["id", "uuid", "registered", "name"]):
        if len(row) != 4:
            sys.exit(f"{path}:{line_number}: expected id, uuid, registered, name; got {row!r}")
        user_id, uuid, registered, name = row
        registered = int(registered) // 1000
        if registered < earliest:
            implausible += 1
            registered = None
        users[int(user_id)] = {"uuid": uuid.lower(), "name": name, "registered": registered}
    print(f"Read {len(users)} plan_users rows; {implausible} with a registration time before --earliest, ignored")
    return users


def player_sessions(path, counts):
    """Yields (user_id, [(start, end), ...]) for each player, sessions in milliseconds sorted by start."""
    current = None
    sessions = []
    for line_number, row in read_tsv(path, ["user_id", "session_start", "session_end"]):
        if len(row) != 3:
            sys.exit(f"{path}:{line_number}: expected user_id, session_start, session_end; got {row!r}")
        user_id, start, end = int(row[0]), int(row[1]), int(row[2])
        counts["rows"] += 1
        if end - start > LONG_SESSION_MS:
            counts["long"] += 1
        if user_id != current:
            if current is not None:
                if user_id < current:
                    sys.exit(f"{path}:{line_number}: sessions are not sorted by user_id (see the query in --help)")
                yield current, sessions
            current = user_id
            sessions = []
        elif start < sessions[-1][0]:
            sys.exit(f"{path}:{line_number}: sessions of user {user_id} are not sorted by start")
        sessions.append((start, end))
    if current is not None:
        yield current, sessions


def summarize(sessions):
    """First start, last start, last end and the length of the union of the sessions, in milliseconds."""
    first_start = sessions[0][0]
    last_start = sessions[-1][0]
    last_end = 0
    total = 0
    run_start = run_end = None
    for start, end in sessions:
        if end < start:
            # A session that never ended properly (crash); it adds nothing to playtime.
            end = start
        last_end = max(last_end, end)
        if run_end is None or start > run_end:
            if run_end is not None:
                total += run_end - run_start
            run_start, run_end = start, end
        else:
            run_end = max(run_end, end)
    total += run_end - run_start
    return first_start, last_start, last_end, total


def build_players(users_path, sessions_path, earliest):
    users = read_users(users_path, earliest)
    players = {}
    counts = {"rows": 0, "long": 0, "unknown": 0}
    for user_id, sessions in player_sessions(sessions_path, counts):
        first_start, last_start, last_end, total = summarize(sessions)
        user = users.get(user_id)
        if user is None:
            counts["unknown"] += 1
            continue
        first_seen = first_start // 1000
        if user["registered"] is not None:
            first_seen = min(first_seen, user["registered"])
        players[user["uuid"]] = {
            "name": user["name"],
            "first_seen": first_seen,
            "last_join": last_start // 1000,
            "last_seen": max(last_start, last_end) // 1000,
            "playtime": total // 1000,
        }
    print(f"Read {counts['rows']} plan_sessions rows; {counts['long']} sessions longer than "
          f"{LONG_SESSION_MS // 3600000} hours, counted as they are; sessions of {counts['unknown']} "
          "user ids not in plan_users, skipped")

    # Registered on the proxy but never stored a session on a shard (e.g. only ever in purgatory)
    no_sessions = 0
    for user in users.values():
        if user["uuid"] not in players and user["registered"] is not None:
            no_sessions += 1
            players[user["uuid"]] = {
                "name": user["name"],
                "first_seen": user["registered"],
                "last_join": user["registered"],
                "last_seen": user["registered"],
                "playtime": 0,
            }
    print(f"{len(players)} players; {no_sessions} of them with no sessions, dated by registration only")
    return players


def write_sql(players, path, batch=1000):
    uuids = sorted(players)
    with open(path, "w", encoding="utf-8") as f:
        for i in range(0, len(uuids), batch):
            values = ",\n".join(
                f"('{uuid}', {players[uuid]['first_seen']}, {players[uuid]['last_join']})"
                for uuid in uuids[i:i + batch]
            )
            f.write(
                "INSERT INTO PlayerDates (player_uuid, start_date, last_join_date) VALUES\n"
                f"{values}\n"
                "ON DUPLICATE KEY UPDATE start_date = LEAST(start_date, VALUES(start_date)), "
                "last_join_date = GREATEST(last_join_date, VALUES(last_join_date));\n"
            )
    print(f"Wrote {len(uuids)} rows of PlayerDates to {path}")


def write_json(path, data):
    """Replaces path with data, keeping its permissions if it exists"""
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    if os.path.exists(path):
        shutil.copystat(path, path + ".tmp")
    os.replace(path + ".tmp", path)


def raise_stats_playtime(players, stats_dir):
    raised = unchanged = 0
    missing = []
    data_version = None
    for uuid, player in sorted(players.items()):
        path = os.path.join(stats_dir, uuid + ".json")
        if not os.path.exists(path):
            missing.append(uuid)
            continue
        with open(path, encoding="utf-8") as f:
            stats = json.load(f)
        data_version = max(data_version or 0, stats.get("DataVersion", 0))
        custom = stats.setdefault("stats", {}).setdefault("minecraft:custom", {})
        plan_ticks = player["playtime"] * 20
        if custom.get("minecraft:play_time", 0) >= plan_ticks:
            unchanged += 1
            continue
        custom["minecraft:play_time"] = plan_ticks
        write_json(path, stats)
        raised += 1

    # Plan players with no stats file get one holding only their playtime
    created = no_playtime = 0
    for uuid in missing:
        if players[uuid]["playtime"] <= 0:
            no_playtime += 1
            continue
        if data_version is None:
            sys.exit(f"No stats files in {stats_dir} to take a DataVersion from")
        stats = {"stats": {"minecraft:custom": {"minecraft:play_time": players[uuid]["playtime"] * 20}},
                 "DataVersion": data_version}
        write_json(os.path.join(stats_dir, uuid + ".json"), stats)
        created += 1
    print(f"Stats play_time: raised to Plan's in {raised} files, already as high in {unchanged}; "
          f"{created} files created with only Plan's playtime, {no_playtime} players with no stats file "
          "and no playtime skipped")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("users", help="plan_users export: id, uuid, registered, name")
    parser.add_argument("sessions", help="plan_sessions export: user_id, session_start, session_end, sorted")
    parser.add_argument("--earliest", default="2016-01-01",
                        help="ignore registration times before this date (default %(default)s)")
    parser.add_argument("--json", help="write every player's dates and playtime here")
    parser.add_argument("--sql", help="write PlayerDates INSERTs here")
    parser.add_argument("--stats-dir", help="raise play_time in these stats files to Plan's where higher")
    args = parser.parse_args()
    if not (args.json or args.sql or args.stats_dir):
        parser.error("nothing to do: give --json, --sql or --stats-dir")

    earliest = int(datetime.strptime(args.earliest, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    players = build_players(args.users, args.sessions, earliest)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(players, f, indent=1, sort_keys=True)
        print(f"Wrote {args.json}")
    if args.sql:
        write_sql(players, args.sql)
    if args.stats_dir:
        raise_stats_playtime(players, args.stats_dir)


if __name__ == "__main__":
    main()
