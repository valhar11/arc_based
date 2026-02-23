#!/usr/bin/env python3
"""Scan dump with multiple Level/Cluster offset combinations to find UWorld."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arc_dump_read import DumpReader

BASE = 0x140000000
ACTORS_OFF = 0x90
COUNT_OFF = 0x98

def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "/home/valrianlibert/arc_raiders_coredump"
    dump = DumpReader(path)
    def is_valid(p):
        return p is not None and 0x10000 < p < 0x800000000000

    # Try many level_off and cluster_off
    level_offs = [0x120, 0x128, 0x130, 0x138, 0x140, 0x148]
    cluster_offs = [0x138, 0x140, 0x148, 0x150, 0x158]
    print("Scanning dump (0xDD0000-0xDE0000) with different Level/Cluster offsets...")
    for level_off in level_offs:
        for cluster_off in cluster_offs:
            for off in range(0xDD0000, 0xDE0000, 0x100):
                ptr_base = dump.read_u64(BASE + off)
                uworld = dump.read_u64(ptr_base) if is_valid(ptr_base) else None
                if not uworld:
                    continue
                level = dump.read_u64(uworld + level_off)
                if not is_valid(level):
                    continue
                cluster = dump.read_u64(level + cluster_off)
                if not is_valid(cluster):
                    continue
                actors_ptr = dump.read_u64(cluster + ACTORS_OFF)
                count = dump.read_u32(cluster + COUNT_OFF)
                if not is_valid(actors_ptr) or count is None or count > 50000:
                    continue
                print(f"  BASE+0x{off:X} level_off=0x{level_off:x} cluster_off=0x{cluster_off:x} -> actors={count}")
                return
    print("No chain found.")

if __name__ == "__main__":
    main()
