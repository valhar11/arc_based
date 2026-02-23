#!/usr/bin/env python3
"""
Scan live game memory (via arc_mem) to find UWorld pointer offset.
Run while in-game. Updates offsets.json with the first valid candidate.
"""
import sys
import os
import json
import struct

BASE = 0x140000000
PERSISTENT_LEVEL_OFF = 0x130
LEVEL_ACTOR_CLUSTER_OFF = 0x148
LEVEL_ACTOR_CONTAINER_ACTORS_OFF = 0x90


def find_game_pid():
    """Return the game process with highest RSS (main exe = most memory)."""
    best_pid, best_rss = None, 0
    for ent in os.listdir("/proc"):
        if not ent.isdigit():
            continue
        try:
            with open(f"/proc/{ent}/cmdline") as f:
                cmd = f.read().replace("\x00", " ").strip()
            if "PioneerGame" not in cmd and "Arc Raiders" not in cmd:
                continue
            with open(f"/proc/{ent}/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss = int(line.split()[1])
                        break
                else:
                    rss = 0
            if rss > best_rss:
                best_rss = rss
                best_pid = int(ent)
        except Exception:
            continue
    return best_pid


def is_valid_ptr(p):
    return p is not None and 0x10000 < p < 0x800000000000


def main():
    pid = find_game_pid()
    if not pid:
        print("Game not found.")
        sys.exit(1)
    print(f"Game PID: {pid}")

    try:
        from arc_mem_client import ArcMemClient
    except ImportError:
        print("arc_mem_client not found.")
        sys.exit(1)

    mem = ArcMemClient()
    if not mem.ping():
        print("/dev/arc_mem not available.")
        sys.exit(1)
    mem.set_target(pid)

    def read_u64(addr):
        d = mem.read_memory(addr, 8)
        return struct.unpack("<Q", d)[0] if d and len(d) == 8 else None

    def read_u32(addr):
        d = mem.read_memory(addr, 4)
        return struct.unpack("<I", d)[0] if d and len(d) == 4 else None

    # Scan range where GWorld often lives (exe .data / .rdata)
    # Try full exe range 0x100000 - 0x2000000 (skip PE header)
    candidates = []
    start_off = 0x100000
    end_off = 0x2000000
    step_coarse = 0x1000
    step_fine = 8

    def check_chain(uworld):
        if not is_valid_ptr(uworld):
            return None
        level = read_u64(uworld + PERSISTENT_LEVEL_OFF)
        if not is_valid_ptr(level):
            return None
        cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF)
        if not is_valid_ptr(cluster):
            return None
        actors_ptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF)
        count = read_u32(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF + 8)
        if not is_valid_ptr(actors_ptr) or count is None or count > 50000:
            return None
        return count

    # Try old offset with 32-bit RVA: UWorld = BASE + *(uint32_t)(BASE+off)
    old_off = 0xDD29EE8
    u32 = read_u32(BASE + old_off)
    if u32 and 0x10000 < u32 < 0x100000000:
        uworld = BASE + u32
        count = check_chain(uworld)
        if count is not None:
            level = read_u64(uworld + PERSISTENT_LEVEL_OFF)
            cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF)
            actors_ptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF)
            candidates.append((old_off, uworld, level, cluster, actors_ptr, count))
            print(f"  candidate (32b RVA) BASE+0x{old_off:X} -> UWorld 0x{uworld:x} actors={count}")

    bases_to_try = [BASE, 0x100200000]
    print("Scanning for UWorld pointer (coarse 0x100000-0x1000000, bases 0x140000000 & 0x100200000)...")
    for base_try in bases_to_try:
        for off in range(start_off, min(end_off, 0x1000000), step_coarse):
            uworld_ptr_base = read_u64(base_try + off)
            uworld = read_u64(uworld_ptr_base) if is_valid_ptr(uworld_ptr_base) else None
            if not uworld and uworld_ptr_base and (uworld_ptr_base & 0xFFFFFFFF) == uworld_ptr_base:
                uworld = base_try + (uworld_ptr_base & 0xFFFFFFFF)
            if not uworld:
                continue
            count = check_chain(uworld)
            if count is None:
                continue
            level = read_u64(uworld + PERSISTENT_LEVEL_OFF)
            cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF)
            actors_ptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF)
            candidates.append((off, uworld, level, cluster, actors_ptr, count))
            print(f"  candidate base=0x{base_try:x} BASE+0x{off:X} -> UWorld 0x{uworld:x} actors={count}")

    if not candidates:
        print("No candidate. Trying fine scan 0xD00000-0xE00000 (step 8)...")
        for off in range(0xD00000, 0xE00000, step_fine):
            uworld_ptr_base = read_u64(BASE + off)
            if not is_valid_ptr(uworld_ptr_base):
                continue
            uworld = read_u64(uworld_ptr_base)
            if not is_valid_ptr(uworld):
                continue
            level = read_u64(uworld + PERSISTENT_LEVEL_OFF)
            if not is_valid_ptr(level):
                continue
            cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF)
            if not is_valid_ptr(cluster):
                continue
            actors_ptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF)
            count = read_u32(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF + 8)
            if not is_valid_ptr(actors_ptr) or count is None or count > 50000:
                continue
            candidates.append((off, uworld, level, cluster, actors_ptr, count))
            print(f"  candidate BASE+0x{off:X} -> actors={count}")
            if len(candidates) >= 3:
                break

    if not candidates:
        print("No valid UWorld chain found. Are you in a game (not menu)?")
        sys.exit(1)

    best = candidates[0]
    off_hex = f"0x{best[0]:X}"
    print(f"\nBest: UWORLD_PTR_BASE_OFF = {off_hex} (actors={best[5]})")

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offsets.json")
    with open(path) as f:
        data = json.load(f)
    data["UWORLD_PTR_BASE_OFF"] = off_hex
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    print(f"Updated {path}")
    print("Run: python3 offset_validator.py")


if __name__ == "__main__":
    main()
