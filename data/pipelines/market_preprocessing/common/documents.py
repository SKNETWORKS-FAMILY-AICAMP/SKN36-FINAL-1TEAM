"""Bounded HWP 5 compound-file/body probe using only the standard library.

This validates text extraction, not the correctness of a manufacturer's certification.
Unsupported container extensions are reported; no file is modified.
"""

import re
import struct
import zlib
from pathlib import Path

END = 0xFFFFFFFE


def compound_streams(path: Path):
    data = path.read_bytes()
    if data[:8] != bytes.fromhex("D0CF11E0A1B11AE1"):
        raise ValueError("not an OLE compound file")
    sector_size = 1 << struct.unpack_from("<H", data, 30)[0]
    mini_size = 1 << struct.unpack_from("<H", data, 32)[0]
    if sector_size not in {512, 4096} or mini_size != 64:
        raise ValueError("unsupported sector layout")

    def sector(index):
        start = (index + 1) * sector_size
        if start + sector_size > len(data):
            raise ValueError("sector outside file")
        return data[start : start + sector_size]

    difat = list(struct.unpack_from("<109I", data, 76))
    if struct.unpack_from("<I", data, 72)[0]:
        raise ValueError("extended DIFAT unsupported by bounded probe")
    fat_sector_count = struct.unpack_from("<I", data, 44)[0]
    fat = []
    for index in difat[:fat_sector_count]:
        fat.extend(struct.unpack("<" + "I" * (sector_size // 4), sector(index)))

    def chain(start, table, read):
        chunks, seen = [], set()
        while start != END:
            if start in seen or start >= len(table):
                raise ValueError("invalid or cyclic sector chain")
            seen.add(start)
            chunks.append(read(start))
            start = table[start]
        return b"".join(chunks)

    directory = chain(struct.unpack_from("<I", data, 48)[0], fat, sector)
    entries = []
    for offset in range(0, len(directory), 128):
        raw = directory[offset : offset + 128]
        if len(raw) < 128 or raw[66] not in {2, 5}:
            continue
        length = struct.unpack_from("<H", raw, 64)[0]
        name = raw[: max(0, length - 2)].decode("utf-16-le", errors="strict")
        start, size = struct.unpack_from("<I", raw, 116)[0], struct.unpack_from("<Q", raw, 120)[0]
        entries.append((name, raw[66], start, size))
    root = next(entry for entry in entries if entry[1] == 5)
    mini_stream = chain(root[2], fat, sector)[: root[3]] if root[3] else b""
    mini_fat_start = struct.unpack_from("<I", data, 60)[0]
    mini_fat_bytes = chain(mini_fat_start, fat, sector) if mini_fat_start != END else b""
    mini_fat = list(struct.unpack("<" + "I" * (len(mini_fat_bytes) // 4), mini_fat_bytes))
    cutoff = struct.unpack_from("<I", data, 56)[0]
    streams = {}
    for name, kind, start, size in entries:
        if kind != 2 or size == 0:
            continue
        raw = (
            chain(start, mini_fat, lambda i: mini_stream[i * mini_size : (i + 1) * mini_size])
            if size < cutoff
            else chain(start, fat, sector)
        )
        streams[name] = raw[:size]
    return streams


def hwp_body_text(path: Path):
    streams = compound_streams(path)
    header = streams.get("FileHeader", b"")
    if not header.startswith(b"HWP Document File") or len(header) < 40:
        raise ValueError("not HWP 5")
    flags = struct.unpack_from("<I", header, 36)[0]
    if flags & 2:
        raise ValueError("password-protected HWP unsupported")
    pieces = []
    for name, raw in streams.items():
        if not re.fullmatch(r"Section\d+", name):
            continue
        body = zlib.decompress(raw, -15) if flags & 1 else raw
        offset = 0
        while offset + 4 <= len(body):
            record = struct.unpack_from("<I", body, offset)[0]
            tag, size = record & 1023, record >> 20
            offset += 4
            if size == 4095:
                size = struct.unpack_from("<I", body, offset)[0]
                offset += 4
            if offset + size > len(body):
                raise ValueError("truncated HWP record")
            if tag == 67:
                pieces.append(body[offset : offset + size].decode("utf-16-le"))
            offset += size
    if not pieces:
        raise ValueError("no paragraph text records")
    return "\n".join(pieces)
