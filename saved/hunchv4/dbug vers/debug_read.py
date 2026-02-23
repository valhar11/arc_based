#!/usr/bin/env python3
"""Quick read of game memory to check base and old UWorld offset."""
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
if not pid:
    print("No game"); sys.exit(1)
mem = ArcMemClient()
mem.set_target(pid)

# Check PE header at base
d = mem.read_memory(BASE, 4)
print(f"BASE 0x{BASE:x} first 4 bytes: {d.hex() if d else None} (expect 4d5a9090 = MZ)")

# Old UWorld offset
off = 0xDD29EE8
d = mem.read_memory(BASE + off, 8)
val = struct.unpack("<Q", d)[0] if d and len(d)==8 else None
print(f"BASE+0x{off:X} (8 bytes): 0x{val:x}" if val is not None else f"BASE+0x{off:X}: read failed")

# Try a few other offsets in .data range
for o in [0xDD0000, 0xDD1000, 0xDD2000, 0xDD3000, 0xDE0000]:
    d = mem.read_memory(BASE + o, 8)
    v = struct.unpack("<Q", d)[0] if d and len(d)==8 else None
    ok = "valid?" if (v and 0x10000 < v < 0x800000000000) else ""
    print(f"  BASE+0x{o:X}: 0x{v:x}" if v else f"  BASE+0x{o:X}: (null)", ok)
