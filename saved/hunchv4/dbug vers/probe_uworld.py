#!/usr/bin/env python3
"""Probe UWorld candidate with different Level/Cluster offsets."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arc_mem_client import ArcMemClient

def find_game_pid():
    best_pid, best_rss = None, 0
    for ent in os.listdir("/proc"):
        if not ent.isdigit(): continue
        try:
            with open(f"/proc/{ent}/cmdline") as f:
                cmd = f.read().replace("\x00", " ").strip()
            if "PioneerGame" not in cmd: continue
            with open(f"/proc/{ent}/status") as f:
                rss = 0
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss = int(line.split()[1])
                        break
            if rss > best_rss:
                best_rss, best_pid = rss, int(ent)
        except Exception: pass
    return best_pid

BASE = 0x140000000
pid = find_game_pid()
mem = ArcMemClient()
mem.set_target(pid)

def read_u64(addr):
    d = mem.read_memory(addr, 8)
    return struct.unpack("<Q", d)[0] if d and len(d)==8 else None
def read_u32(addr):
    d = mem.read_memory(addr, 4)
    return struct.unpack("<I", d)[0] if d and len(d)==4 else None

def is_valid_ptr(p):
    return p is not None and 0x10000 < p < 0x800000000000

# UWorld candidate from 32-bit value at old offset
uworld_cand = BASE + 0x31e42920
print(f"Trying UWorld candidate 0x{uworld_cand:x}")

ACTORS_OFF = 0x90
COUNT_OFF = 0x98

for level_off in [0x120, 0x128, 0x130, 0x138, 0x140]:
    level = read_u64(uworld_cand + level_off)
    if not is_valid_ptr(level):
        continue
    for cluster_off in [0x138, 0x140, 0x148, 0x150, 0x158]:
        cluster = read_u64(level + cluster_off)
        if not is_valid_ptr(cluster):
            continue
        actors_ptr = read_u64(cluster + ACTORS_OFF)
        count = read_u32(cluster + COUNT_OFF)
        if is_valid_ptr(actors_ptr) and count is not None and 0 <= count <= 50000:
            print(f"  OK: level_off=0x{level_off:x} cluster_off=0x{cluster_off:x} -> actors={count}")
