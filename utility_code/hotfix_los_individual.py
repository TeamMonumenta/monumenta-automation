#!/usr/bin/env pypy3

import os
import re
import sys
from lib_py3.library_of_souls import LibraryOfSouls

if __name__ == '__main__':
    if len(sys.argv) < 3:
        print(f"Usage: {sys.argv[0]} <--play/--stage/--volt> [names]")
        print("'names' is a list of full names of mobs (including spaces and such, not the name used in /los)")
        print("The mob names may need to be wrapped in quotes to not get split in half")
        print('Example: ./hotfix_los_individual.py --play "Apex Broodguard" "Apex Broodguard Mount" "Broodguard Burrow"')
        sys.exit()
    args = sys.argv[1:]
    if args[0] != "--play" and args[0] != "--stage" and args[0] != "--volt":
        print(f"first argument must be one of --play --stage --volt")
        sys.exit()
    domain = args[0][2:]
    print(f"domain is {domain}")
    names = args[1:]
    los_build = LibraryOfSouls("/home/epic/project_epic/server_config/data/plugins/all/LibraryOfSouls/souls_database.json")
    nbts = []
    for name in names:
        nbt = los_build.get_soul_current_nbt(name)
        if nbt is None:
            print(f"Could not find soul '{name}', are you sure this is the correct name? (full name of the mob with spaces etc., not the /los name)")
            continue
        print(f"Got soul {name}")
        nbts.append(nbt)
    hosts = ["m17", "m18", "m19"]
    for host in hosts:
        print(host)
        los_live = LibraryOfSouls(f"/home/epic/{domain}/{host}/server_config/data/plugins/all/LibraryOfSouls/souls_database.json")
        for nbt in nbts:
            los_live.add_soul(nbt, overwrite=True)
        los_live.save()
