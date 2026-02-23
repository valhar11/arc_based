#!/usr/bin/env python3
"""
Trouve UWorld en live: lit le code exe du processus jeu pour trouver les
instructions "mov rax,[rip+disp32]", calcule l'offset .data, puis valide
la chaîne en lisant la mémoire live.
"""
import os
import sys
import json
import struct

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arc_mem_client import ArcMemClient

def find_game_pid():
    best_pid, best_rss = None, 0
    for ent in os.listdir("/proc"):
        if not ent.isdigit():
            continue
        try:
            with open(f"/proc/{ent}/cmdline") as f:
                cmd = f.read().replace("\x00", " ").strip()
            if "PioneerGame" not in cmd:
                continue
            with open(f"/proc/{ent}/status") as f:
                rss = 0
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss = int(line.split()[1])
                        break
            if rss > best_rss:
                best_rss, best_pid = rss, int(ent)
        except Exception:
            continue
    return best_pid


def get_exe_region(pid):
    """Retourne (start, end) de la première région exe qui ressemble au module principal."""
    best_start, best_end = None, 0
    try:
        with open(f"/proc/{pid}/maps") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 6:
                    continue
                addrs = parts[0].split("-")
                start, end = int(addrs[0], 16), int(addrs[1], 16)
                perms = parts[1]
                path = parts[5] if len(parts) > 5 else ""
                if "x" in perms and "PioneerGame" in path and (end - start) > best_end:
                    best_end = end - start
                    best_start, best_end = start, end
    except Exception:
        pass
    return (best_start, best_end) if best_start else (0x140000000, 0x140600000)


def main():
    pid = find_game_pid()
    if not pid:
        print("Jeu non trouvé.")
        sys.exit(1)
    print(f"PID: {pid}")

    mem = ArcMemClient()
    if not mem.ping():
        print("/dev/arc_mem non disponible.")
        sys.exit(1)
    mem.set_target(pid)

    def read_u64(addr):
        d = mem.read_memory(addr, 8)
        return struct.unpack("<Q", d)[0] if d and len(d) == 8 else None

    def read_u32(addr):
        d = mem.read_memory(addr, 4)
        return struct.unpack("<I", d)[0] if d and len(d) == 4 else None

    def is_valid_ptr(p):
        return p is not None and 0x10000 < p < 0x800000000000

    base = 0x140000000
    exe_start, exe_end = get_exe_region(pid)
    if exe_start and exe_start != base:
        print(f"Région exe détectée: 0x{exe_start:x}-0x{exe_end:x}")
        base = exe_start

    # Lire jusqu'à 6 MB de code exe
    region_end = min(exe_start + 0x600000, exe_end) if exe_start else base + 0x600000
    chunk_size = 1024 * 1024
    refs = []
    pattern = b"\x48\x8B\x05"
    pos = exe_start if exe_start else base
    print(f"Scan du code 0x{pos:x}-0x{region_end:x}...")
    while pos < region_end:
        data = mem.read_memory(pos, chunk_size)
        if not data:
            pos += chunk_size
            continue
        for i in range(len(data) - 7):
            if data[i:i+3] != pattern:
                continue
            disp32 = struct.unpack("<i", data[i+3:i+7])[0]
            instr_addr = pos + i
            target_addr = instr_addr + 7 + disp32
            offset_from_base = target_addr - base
            if 0 < offset_from_base <= 0x10000000:
                refs.append((instr_addr, target_addr, offset_from_base))
        pos += chunk_size
    print(f"  -> {len(refs)} refs mov rax,[rip+disp32]")

    LEVEL_OFFS = [0x120, 0x128, 0x130, 0x138, 0x140, 0x148]
    CLUSTER_OFFS = [0x138, 0x140, 0x148, 0x150, 0x158]
    ACTORS_OFF, COUNT_OFF = 0x90, 0x98

    def check_chain(uworld):
        for level_off in LEVEL_OFFS:
            level = read_u64(uworld + level_off)
            if not is_valid_ptr(level):
                continue
            for cluster_off in CLUSTER_OFFS:
                cluster = read_u64(level + cluster_off)
                if not is_valid_ptr(cluster):
                    continue
                actors_ptr = read_u64(cluster + ACTORS_OFF)
                count = read_u32(cluster + COUNT_OFF)
                if is_valid_ptr(actors_ptr) and count is not None and 0 <= count <= 50000:
                    return (level_off, cluster_off, count)
        return None

    candidates = []
    for instr_addr, target_addr, offset_from_base in refs:
        ptr_value = read_u64(target_addr)
        if not ptr_value:
            continue
        uworld = read_u64(ptr_value) if is_valid_ptr(ptr_value) else ptr_value if is_valid_ptr(ptr_value) else None
        if not uworld:
            continue
        result = check_chain(uworld)
        if result is not None:
            level_off, cluster_off, count = result
            candidates.append({
                "UWORLD_PTR_BASE_OFF": offset_from_base,
                "level_off": level_off,
                "cluster_off": cluster_off,
                "actors_count": count,
            })
            print(f"  Candidat: offset=0x{offset_from_base:X} level_off=0x{level_off:x} cluster_off=0x{cluster_off:x} actors={count}")
        if len(candidates) >= 3:
            break

    if not candidates:
        print("Aucun candidat trouvé. Es-tu en partie (pas au menu) ?")
        sys.exit(1)

    best = candidates[0]
    path_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offsets.json")
    with open(path_json) as f:
        data = json.load(f)
    data["BASE"] = f"0x{base:x}"
    data["UWORLD_PTR_BASE_OFF"] = f"0x{best['UWORLD_PTR_BASE_OFF']:X}"
    data["PERSISTENT_LEVEL_OFF"] = f"0x{best['level_off']:x}"
    data["LEVEL_ACTOR_CLUSTER_OFF"] = f"0x{best['cluster_off']:x}"
    with open(path_json, "w") as f:
        json.dump(data, f, indent=2)
    print(f"\n-> offsets.json mis à jour (BASE=0x{base:x}, UWORLD_PTR_BASE_OFF, Level, Cluster).")
    print("   Lance: python3 offset_validator.py")


if __name__ == "__main__":
    main()
