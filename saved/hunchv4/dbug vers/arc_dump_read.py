#!/usr/bin/env python3
"""
Read arc_dump.*.bin (format from kernel/arc_dump.c) to resolve virtual addresses
and help find offsets (e.g. UWorld pointer, chain validation).

Usage:
  python3 arc_dump_read.py dump.bin 0x140000000 32
  python3 arc_dump_read.py dump.bin --regions
  python3 arc_dump_read.py dump.bin --search "48 8B 05" --region 0x140000000
  python3 arc_dump_read.py dump.bin --suggest-uworld
"""
import struct
import sys
import os
import re

MAGIC = b"ARCDUMP1"
BASE_DEFAULT = 0x140000000


class DumpReader:
    """Parse ARCDUMP1 file and read virtual address space."""

    def __init__(self, path):
        self.path = path
        self.regions = []  # (start, end, file_offset)
        self._fp = None
        self._load(path)

    def _load(self, path):
        with open(path, "rb") as f:
            magic = f.read(8)
            if magic != MAGIC:
                raise ValueError(f"Invalid magic: expected ARCDUMP1, got {magic!r}")
            nr = struct.unpack("<Q", f.read(8))[0]
            for _ in range(nr):
                start = struct.unpack("<Q", f.read(8))[0]
                length = struct.unpack("<Q", f.read(8))[0]
                file_off = f.tell()
                self.regions.append((start, start + length, file_off))
                f.seek(file_off + length)
        self.regions.sort(key=lambda r: r[0])

    def _find_region(self, addr):
        for start, end, file_off in self.regions:
            if start <= addr < end:
                return start, end, file_off
        return None

    def read(self, addr, size):
        """Read up to `size` bytes at virtual address `addr`. Returns bytes or None."""
        out = []
        remaining = size
        current = addr
        while remaining > 0:
            r = self._find_region(current)
            if not r:
                break
            start, end, file_off = r
            offset_in_region = current - start
            avail = min(remaining, end - current)
            with open(self.path, "rb") as f:
                f.seek(file_off + offset_in_region)
                out.append(f.read(avail))
            remaining -= len(out[-1])
            current += len(out[-1])
        if not out:
            return None
        return b"".join(out)

    def read_u64(self, addr):
        data = self.read(addr, 8)
        return struct.unpack("<Q", data)[0] if data and len(data) == 8 else None

    def read_u32(self, addr):
        data = self.read(addr, 4)
        return struct.unpack("<I", data)[0] if data and len(data) == 4 else None

    def regions_containing(self, addr_min, addr_max):
        """Yield (start, end, file_off) for regions overlapping [addr_min, addr_max)."""
        for start, end, file_off in self.regions:
            if end <= addr_min or start >= addr_max:
                continue
            yield start, end, file_off


def pattern_to_bytes(pat):
    """Convert '48 8B 05 ?? ?? ?? ??' to list (0x48, 0x8B, 0x05, None, None, ...)."""
    out = []
    for part in pat.split():
        part = part.strip()
        if part == "?" or part == "??":
            out.append(None)
        else:
            out.append(int(part, 16))
    return out


def search_in_region(dump, pattern_str, region_start=None, region_end=None, max_hits=20):
    """Search for byte pattern in dump. ?? = wildcard."""
    pattern = pattern_to_bytes(pattern_str)
    hits = []
    for start, end, file_off in dump.regions:
        if region_start is not None and region_end is not None:
            if end <= region_start or start >= region_end:
                continue
        chunk_size = 1024 * 1024
        pos = start
        with open(dump.path, "rb") as f:
            while pos < end and len(hits) < max_hits:
                length = min(chunk_size, end - pos)
                f.seek(file_off + (pos - start))
                data = f.read(length)
                for i in range(len(data) - len(pattern) + 1):
                    match = all(
                        p is None or data[i + j] == p for j, p in enumerate(pattern)
                    )
                    if match:
                        hits.append(pos + i)
                pos += length
    return hits


def suggest_uworld(dump, base=BASE_DEFAULT, uworld_off_candidates=None):
    """
    Scan .rdata/.data-like regions for pointers that could be UWorld.
    Returns list of (file_offset_or_addr, suggested_uworld_ptr).
    """
    if uworld_off_candidates is None:
        # Common GWorld offset range in exe (example)
        uworld_off_candidates = range(0xD00000, 0xE00000, 8)
    candidates = []
    for start, end, file_off in dump.regions:
        if not (base <= start < base + 0x2000000):
            continue
        # Prefer rdata/data (readable, often no execute)
        with open(dump.path, "rb") as f:
            f.seek(file_off)
            data = f.read(min(end - start, 2 * 1024 * 1024))
        for i in range(0, len(data) - 8, 8):
            ptr = struct.unpack("<Q", data[i : i + 8])[0]
            if not (0x140000000 < ptr < 0x800000000000):
                continue
            # Could validate: follow ptr -> read 0x130 -> level, 0x148 -> cluster
            candidates.append((start + i, ptr))
    return candidates[:50]


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    dump_path = sys.argv[1]
    if not os.path.exists(dump_path):
        print(f"File not found: {dump_path}")
        sys.exit(1)
    try:
        dump = DumpReader(dump_path)
    except Exception as e:
        print(f"Load error: {e}")
        sys.exit(1)

    if len(sys.argv) == 2:
        print("Regions (first 30):")
        for start, end, _ in dump.regions[:30]:
            print(f"  0x{start:x}-0x{end:x} ({ (end - start) / (1024*1024):.1f} MiB)")
        print(f"... total {len(dump.regions)} regions")
        return

    if sys.argv[2] == "--regions":
        for start, end, _ in dump.regions:
            print(f"0x{start:x}-0x{end:x} ({ (end - start) / (1024*1024):.1f} MiB)")
        return

    if sys.argv[2] == "--search":
        pattern = sys.argv[3] if len(sys.argv) > 3 else "48 8B 05"
        region_start = region_end = None
        if "--region" in sys.argv:
            idx = sys.argv.index("--region")
            if idx + 1 < len(sys.argv):
                region_start = int(sys.argv[idx + 1], 0)
                region_end = region_start + 0x1000000
        hits = search_in_region(dump, pattern, region_start, region_end)
        print(f"Pattern '{pattern}' -> {len(hits)} hits")
        for addr in hits[:30]:
            print(f"  0x{addr:x}")
        return

    if sys.argv[2] == "--suggest-uworld":
        base = int(sys.argv[3], 0) if len(sys.argv) > 3 else BASE_DEFAULT
        cands = suggest_uworld(dump, base)
        print(f"Possible UWorld pointer locations (base=0x{base:x}, first 20):")
        for file_addr, ptr in cands[:20]:
            off = file_addr - base
            print(f"  BASE+0x{off:x} -> ptr 0x{ptr:x}")
        return

    if sys.argv[2] == "--find-uworld":
        base = int(sys.argv[3], 0) if len(sys.argv) > 3 else BASE_DEFAULT
        PERSISTENT_LEVEL_OFF = 0x130
        LEVEL_ACTOR_CLUSTER_OFF = 0x148
        LEVEL_ACTOR_CONTAINER_ACTORS_OFF = 0x90
        def is_valid(p):
            return p is not None and 0x10000 < p < 0x800000000000
        candidates = []
        for off in range(0xD00000, 0xE00000, 8):
            ptr_base = dump.read_u64(base + off)
            uworld = dump.read_u64(ptr_base) if is_valid(ptr_base) else None
            if not uworld:
                continue
            level = dump.read_u64(uworld + PERSISTENT_LEVEL_OFF)
            if not is_valid(level):
                continue
            cluster = dump.read_u64(level + LEVEL_ACTOR_CLUSTER_OFF)
            if not is_valid(cluster):
                continue
            actors_ptr = dump.read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF)
            count = dump.read_u32(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF + 8)
            if not is_valid(actors_ptr) or count is None or count > 50000:
                continue
            candidates.append((off, uworld, count))
            print(f"  BASE+0x{off:X} -> UWorld 0x{uworld:x} actors={count}")
        if candidates:
            print(f"\nFirst candidate: UWORLD_PTR_BASE_OFF = 0x{candidates[0][0]:X}")
        else:
            print("No UWorld chain found in dump (range 0xD00000-0xE00000).")
        return

    # read addr [size]
    addr = int(sys.argv[2], 0)
    size = int(sys.argv[3], 0) if len(sys.argv) > 3 else 32
    data = dump.read(addr, size)
    if not data:
        print(f"No data at 0x{addr:x}")
        sys.exit(1)
    print(f"0x{addr:x} ({len(data)} bytes):")
    for i in range(0, len(data), 16):
        chunk = data[i : i + 16]
        hexs = " ".join(f"{b:02x}" for b in chunk)
        ascii_ = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        print(f"  {addr+i:016x}  {hexs:<48}  {ascii_}")


if __name__ == "__main__":
    main()
