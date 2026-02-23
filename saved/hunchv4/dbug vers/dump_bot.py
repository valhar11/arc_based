#!/usr/bin/env python3
"""Dump ALL actors (except containers/items) within 100m radius"""
import struct
import os
import sys
import math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arc_mem_client import ArcMemClient

BASE = 0x140000000
UWORLD_PTR_BASE_OFF = 0x0DDA1280
CDO_OFF = 0x00B0
ROOT_OFF = 0x230
POS_OFF = 0x248

# CDO types to SKIP (containers, loot) - DISABLED for debugging
SKIP_CDO_TYPES = {
    # 0x00080000,  # Container/Chest
    # 0x000C0000,  # Loot/Item
}

# Known CDO types for labeling
CDO_NAMES = {
    0x010E0000: "PLAYER",
    0x000A0000: "BOT_WASP",
    0x00080000: "CONTAINER",
    0x000C0000: "LOOT",
}

def find_game_pid():
    for pid in os.listdir('/proc'):
        if pid.isdigit():
            try:
                task_path = f'/proc/{pid}/task'
                if os.path.exists(task_path) and len(os.listdir(task_path)) > 100:
                    with open(f'/proc/{pid}/comm') as f:
                        if 'GameThread' in f.read():
                            return int(pid)
            except:
                pass
    return None

def is_valid_ptr(p):
    return 0x10000 < p < 0x800000000000

mem = ArcMemClient()
pid = find_game_pid()
if not pid:
    print("Game not found")
    sys.exit(1)

mem.set_target(pid)
print(f"[+] PID: {pid}")

def read_u64(addr):
    d = mem.read_memory(addr, 8)
    return struct.unpack('<Q', d)[0] if d and len(d) == 8 else 0

def read_u32(addr):
    d = mem.read_memory(addr, 4)
    return struct.unpack('<I', d)[0] if d and len(d) == 4 else 0

def read_pos(addr):
    """Read position from RootComponent"""
    root = read_u64(addr + ROOT_OFF)
    if not is_valid_ptr(root):
        return None
    d = mem.read_memory(root + POS_OFF, 24)
    if not d or len(d) < 24:
        return None
    return struct.unpack('<3d', d)

# Get UWorld
uworld_base = read_u64(BASE + UWORLD_PTR_BASE_OFF)
uworld = read_u64(uworld_base)
print(f"[+] UWorld: 0x{uworld:x}")

levels_ptr = read_u64(uworld + 0x228)
levels_count = read_u32(uworld + 0x230)
print(f"[+] Levels: {levels_count}")

# First find local player for distance calc
player_pos = None
player_addr = 0

# Collect all actors first
all_actors = []
for lvl_idx in range(min(levels_count, 50)):
    level = read_u64(levels_ptr + lvl_idx * 8)
    if not is_valid_ptr(level):
        continue

    actors_ptr = read_u64(level + 0x108)
    actors_count = read_u32(level + 0x110)
    if not is_valid_ptr(actors_ptr) or actors_count < 1 or actors_count > 5000:
        continue

    for i in range(min(actors_count, 2000)):
        actor = read_u64(actors_ptr + i * 8)
        if not is_valid_ptr(actor):
            continue

        cdo = read_u32(actor + CDO_OFF)
        cdo_type = cdo & 0xFFFF0000

        # Find player first
        if cdo_type == 0x010E0000 and player_pos is None:
            pos = read_pos(actor)
            if pos:
                player_pos = pos
                player_addr = actor
                print(f"[+] Local player @ 0x{actor:x} pos=({pos[0]:.0f}, {pos[1]:.0f}, {pos[2]:.0f})")

        all_actors.append((actor, cdo_type))

if player_pos is None:
    print("[-] Could not find local player!")
    sys.exit(1)

# Filter actors within 200m (20000 cm) that aren't containers/items
RADIUS = 20000  # 200m in cm
nearby_actors = []

for actor, cdo_type in all_actors:
    # Skip containers and loot
    if cdo_type in SKIP_CDO_TYPES:
        continue

    # Skip local player
    if actor == player_addr:
        continue

    pos = read_pos(actor)
    if not pos:
        continue

    # Calculate distance
    dx = pos[0] - player_pos[0]
    dy = pos[1] - player_pos[1]
    dz = pos[2] - player_pos[2]
    dist = math.sqrt(dx*dx + dy*dy + dz*dz)

    if dist <= RADIUS:
        type_name = CDO_NAMES.get(cdo_type, f"UNK_{cdo_type:08x}")
        nearby_actors.append((actor, cdo_type, type_name, dist, pos))

print(f"\n[+] Found {len(nearby_actors)} actors within {RADIUS/100:.0f}m (excluding containers/items)")

if not nearby_actors:
    print("[-] No actors to dump")
    sys.exit(1)

# Sort by distance
nearby_actors.sort(key=lambda x: x[3])

# Dump all actors to single file
output_file = "/tmp/actors_dump.txt"
with open(output_file, "w") as f:
    f.write(f"ACTOR DUMP - {len(nearby_actors)} actors within {RADIUS/100:.0f}m\n")
    f.write(f"Player @ 0x{player_addr:x} pos=({player_pos[0]:.0f}, {player_pos[1]:.0f}, {player_pos[2]:.0f})\n")
    f.write("="*100 + "\n\n")

    for actor, cdo_type, type_name, dist, pos in nearby_actors:
        print(f"[*] Dumping {type_name} @ 0x{actor:x} dist={dist/100:.1f}m")

        f.write(f"\n{'#'*100}\n")
        f.write(f"# {type_name} @ 0x{actor:x}\n")
        f.write(f"# CDO: 0x{cdo_type:08x}\n")
        f.write(f"# Distance: {dist/100:.1f}m\n")
        f.write(f"# Position: ({pos[0]:.0f}, {pos[1]:.0f}, {pos[2]:.0f})\n")
        f.write(f"{'#'*100}\n\n")

        # Dump 8KB
        dump = mem.read_memory(actor, 0x2000)
        if not dump:
            f.write("[DUMP FAILED]\n")
            continue

        for off in range(0, len(dump), 8):
            val = struct.unpack_from('<Q', dump, off)[0]
            line = f"+0x{off:04x}: 0x{val:016x}"
            if is_valid_ptr(val):
                line += "  <-- PTR"
            f.write(line + "\n")

        f.write("\n")

print(f"\n[+] Saved to {output_file}")
print(f"[+] DONE - {len(nearby_actors)} actors dumped")
