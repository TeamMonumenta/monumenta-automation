#!/usr/bin/env python3
"""Copies chunks from a region file into a new region file, as stored, without decoding them

Used to make the fixture world from real worlds, so that the fixtures don't depend on the library they test:

    copy_chunks.py <source r.X.Z.mca> <new r.X.Z.mca> <chunk x>,<chunk z> [...]
"""
import struct
import sys

SECTOR = 4096


def copy_chunks(source_path, dest_path, chunks):
    with open(source_path, "rb") as fp:
        source = fp.read()

    header = bytearray(2 * SECTOR)  # chunk locations, then timestamps
    body = bytearray()
    next_sector = 2
    for cx, cz in chunks:
        index = (cx & 31) + (cz & 31) * 32
        location = struct.unpack(">I", source[4 * index:4 * index + 4])[0]
        offset = location >> 8
        if offset == 0:
            sys.exit(f"Chunk {cx},{cz} is not in {source_path}")
        length = struct.unpack(">I", source[offset * SECTOR:offset * SECTOR + 4])[0]
        if source[offset * SECTOR + 4] & 0x80:
            sys.exit(f"Chunk {cx},{cz} is stored in a separate .mcc file, which this doesn't copy")

        data = source[offset * SECTOR:offset * SECTOR + 4 + length]
        data += b"\0" * (-len(data) % SECTOR)
        sectors = len(data) // SECTOR
        header[4 * index:4 * index + 4] = struct.pack(">I", (next_sector << 8) | sectors)
        header[SECTOR + 4 * index:SECTOR + 4 * index + 4] = source[SECTOR + 4 * index:SECTOR + 4 * index + 4]
        body += data
        next_sector += sectors

    with open(dest_path, "wb") as fp:
        fp.write(bytes(header) + bytes(body))


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    copy_chunks(sys.argv[1], sys.argv[2], [tuple(int(part) for part in arg.split(",")) for arg in sys.argv[3:]])
