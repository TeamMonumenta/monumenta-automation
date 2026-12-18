# Test fixtures

`world/` is a small world in the current format (DataVersion 3700), taken from play's King's Valley after the
2026-12-17 weekly update:

- `region/r.2.5.mca`: chunks 75,167 and 76,166, two of the chunks with the most items in containers
- `entities/r.-2.-1.mca`: chunk -45,-9, with 22 entities holding 501 items
- `level.dat`: King's Valley's, with the singleplayer `Data.Player` compound removed

The chunks were copied with `copy_chunks.py`, which moves the stored bytes without decoding them.

`world/playerdata/00000000-0000-0000-0000-000000000001.dat` is a real player with 476 items, made anonymous: their
UUID (also where their items name them as the infuser) is replaced by 00000000-0000-0000-0000-000000000001, their
name by `TestPlayer`, the login and play times are zeroed, and `LastDeathLocation`, `XpSeed` and `WorldUUIDLeast`/`Most`
are removed.

The tests count what is in these files, so replacing a fixture means updating those counts.
