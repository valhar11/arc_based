#!/usr/bin/env python3
"""
Validate current offsets (from offsets.json or mem_server defaults) with live memory
via arc_mem. Use after a game patch to check if offsets still work.

Usage:
  python3 offset_validator.py [pid]
  python3 offset_validator.py --dump offsets.json
"""
import sys
import os
import json
import struct

# Same names as mem_server
BASE = 0x140000000
UWORLD_PTR_BASE_OFF = 0xDD29EE8
PERSISTENT_LEVEL_OFF = 0x130
LEVEL_ACTOR_CLUSTER_OFF = 0x148
LEVEL_ACTOR_CONTAINER_ACTORS_OFF = 0x90
UWORLD_LEVELS_ARRAY_OFF = None   # Chain B: UWorld+0x230 = Levels TArray
LEVEL_ACTORS_ARRAY_OFF = None    # Chain B: Level+0x108 = Actors TArray
ROOT_COMPONENT_OFF = 0x220
POS_OFF = 0x290

def load_offsets():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offsets.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        data = json.load(f)
    out = {}
    for k, v in data.items():
        if k.startswith("_"):
            continue
        if v is None:
            out[k] = None
        elif isinstance(v, str):
            out[k] = int(v, 0)
        elif isinstance(v, (int, float)):
            out[k] = int(v)
    return out


def find_game_pid():
    try:
        with open("/proc/self/mountinfo") as f:
            pass
    except Exception:
        pass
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


def get_exe_base_from_maps(pid):
    """Retourne la base (start) du module exe PioneerGame dans /proc/pid/maps."""
    best_start, best_size = None, 0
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
                if "x" in perms and "PioneerGame" in path and (end - start) > best_size:
                    best_size = end - start
                    best_start = start
    except Exception:
        pass
    return best_start


def is_valid_ptr(p):
    return p is not None and 0x10000 < p < 0x800000000000


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--dump":
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offsets.json")
        if not os.path.exists(path):
            print(f"No {path}")
            sys.exit(1)
        with open(path) as f:
            print(f.read())
        return

    pid = None
    if len(sys.argv) >= 2 and sys.argv[1] != "--dump":
        pid = int(sys.argv[1])
    if pid is None:
        pid = find_game_pid()
    if not pid:
        print("Game not found. Run with: python3 offset_validator.py <pid>")
        sys.exit(1)

    ov = load_offsets()
    if ov:
        for k, v in ov.items():
            if k.startswith("_"):
                continue
            if k in globals():
                globals()[k] = v
            elif k in ("UWORLD_LEVELS_ARRAY_OFF", "LEVEL_ACTORS_ARRAY_OFF"):
                globals()[k] = v

    try:
        from arc_mem_client import ArcMemClient
    except ImportError:
        print("arc_mem_client not found. Run from dbug vers/ or set PYTHONPATH.")
        sys.exit(1)

    mem = ArcMemClient()
    if not mem.ping():
        print("/dev/arc_mem not available. Load: sudo insmod arc_mem_stealth.ko")
        sys.exit(1)
    mem.set_target(pid)

    def read_u64(addr):
        d = mem.read_memory(addr, 8)
        return struct.unpack("<Q", d)[0] if d and len(d) == 8 else None

    def read_u32(addr):
        d = mem.read_memory(addr, 4)
        return struct.unpack("<I", d)[0] if d and len(d) == 4 else None

    errors = []
    ok = []
    use_chain_b = (UWORLD_LEVELS_ARRAY_OFF is not None and LEVEL_ACTORS_ARRAY_OFF is not None)

    # 1) UWorld pointer at BASE + UWORLD_PTR_BASE_OFF
    uworld_ptr_base = read_u64(BASE + UWORLD_PTR_BASE_OFF)
    if not is_valid_ptr(uworld_ptr_base):
        errors.append(f"UWorld ptr base at BASE+0x{UWORLD_PTR_BASE_OFF:X} invalid: {uworld_ptr_base}")
    else:
        ok.append(f"UWorld ptr base: 0x{uworld_ptr_base:x}")

    uworld = read_u64(uworld_ptr_base) if is_valid_ptr(uworld_ptr_base) else None
    if not is_valid_ptr(uworld):
        errors.append(f"UWorld deref invalid: {uworld}")
    else:
        ok.append(f"UWorld: 0x{uworld:x}")

    chain_b_ok = False
    if use_chain_b and is_valid_ptr(uworld):
        # Chaîne B: UWorld.Levels[] -> Level[0] -> Actors TArray
        levels_ptr = read_u64(uworld + UWORLD_LEVELS_ARRAY_OFF)
        levels_count = read_u32(uworld + UWORLD_LEVELS_ARRAY_OFF + 8)
        if not is_valid_ptr(levels_ptr):
            errors.append(f"Chain B: Levels ptr (UWorld+0x{UWORLD_LEVELS_ARRAY_OFF:X}) invalid: {levels_ptr}")
        elif levels_count is None or levels_count <= 0 or levels_count > 500:
            errors.append(f"Chain B: Levels count invalid: {levels_count}")
        else:
            ok.append(f"Chain B: Levels ptr: 0x{levels_ptr:x} count={levels_count}")
            level0 = read_u64(levels_ptr)
            if not is_valid_ptr(level0):
                errors.append(f"Chain B: Level[0] invalid: {level0}")
            else:
                ok.append(f"Chain B: Level[0]: 0x{level0:x}")
                actors_ptr_b = read_u64(level0 + LEVEL_ACTORS_ARRAY_OFF)
                actors_count_b = read_u32(level0 + LEVEL_ACTORS_ARRAY_OFF + 8)
                if not is_valid_ptr(actors_ptr_b):
                    errors.append(f"Chain B: Actors ptr (Level+0x{LEVEL_ACTORS_ARRAY_OFF:X}) invalid: {actors_ptr_b}")
                elif actors_count_b is None or actors_count_b < 0 or actors_count_b > 50000:
                    errors.append(f"Chain B: Actors count suspicious: {actors_count_b}")
                else:
                    ok.append(f"Chain B: Actors ptr: 0x{actors_ptr_b:x} count={actors_count_b}")
                    chain_b_ok = True

    if not use_chain_b:
        # 2–4) Chaîne A: PersistentLevel -> ActorCluster -> Actors
        level = read_u64(uworld + PERSISTENT_LEVEL_OFF) if is_valid_ptr(uworld) else None
        if not is_valid_ptr(level):
            errors.append(f"PersistentLevel (UWorld+0x{PERSISTENT_LEVEL_OFF:X}) invalid: {level}")
        else:
            ok.append(f"PersistentLevel: 0x{level:x}")

        cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF) if is_valid_ptr(level) else None
        if not is_valid_ptr(cluster):
            errors.append(f"ActorCluster (Level+0x{LEVEL_ACTOR_CLUSTER_OFF:X}) invalid: {cluster}")
        else:
            ok.append(f"ActorCluster: 0x{cluster:x}")

        actors_ptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF) if is_valid_ptr(cluster) else None
        actors_count = read_u32(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF + 8) if is_valid_ptr(cluster) else None
        if not is_valid_ptr(actors_ptr):
            errors.append(f"Actors TArray ptr invalid: {actors_ptr}")
        else:
            ok.append(f"Actors ptr: 0x{actors_ptr:x}")
        if actors_count is not None and (actors_count < 0 or actors_count > 50000):
            errors.append(f"Actors count suspicious: {actors_count}")
        elif actors_count is not None:
            ok.append(f"Actors count: {actors_count}")

    print(f"PID {pid} | Offsets: {'offsets.json' if ov else 'defaults'}" + (" (Chain B)" if use_chain_b else " (Chain A)"))
    for s in ok:
        print(f"  [OK] {s}")
    for s in errors:
        print(f"  [FAIL] {s}")

    if chain_b_ok:
        print("\n-> Offsets (Chain B) look valid. ESP should work.")
        sys.exit(0)

    if errors:
        if not use_chain_b:
            # Si le premier échec est "UWorld ptr base invalid", essayer la base réelle depuis maps (Chain A)
            try_base = get_exe_base_from_maps(pid)
            if try_base and try_base != BASE and "UWorld ptr base" in str(errors[0]):
                print(f"\n[*] BASE 0x{BASE:x} invalide. Essai avec la base exe du processus: 0x{try_base:x}")
                uworld_ptr_base = read_u64(try_base + UWORLD_PTR_BASE_OFF)
                if is_valid_ptr(uworld_ptr_base):
                    uworld = read_u64(uworld_ptr_base)
                    if is_valid_ptr(uworld):
                        level = read_u64(uworld + PERSISTENT_LEVEL_OFF)
                        if is_valid_ptr(level):
                            cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF)
                            if is_valid_ptr(cluster):
                                actors_ptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF)
                                actors_count = read_u32(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF + 8)
                                if is_valid_ptr(actors_ptr) and actors_count is not None and 0 <= actors_count <= 50000:
                                    print(f"  [OK] UWorld ptr base: 0x{uworld_ptr_base:x}")
                                    print(f"  [OK] UWorld: 0x{uworld:x}")
                                    print(f"  [OK] PersistentLevel: 0x{level:x}")
                                    print(f"  [OK] ActorCluster: 0x{cluster:x}")
                                    print(f"  [OK] Actors ptr: 0x{actors_ptr:x}")
                                    print(f"  [OK] Actors count: {actors_count}")
                                    path_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offsets.json")
                                    if os.path.exists(path_json):
                                        with open(path_json) as f:
                                            data = json.load(f)
                                        data["BASE"] = f"0x{try_base:x}"
                                        with open(path_json, "w") as f:
                                            json.dump(data, f, indent=2)
                                        print(f"\n-> BASE corrigée dans offsets.json (0x{try_base:x}). Offsets valides.")
                                    else:
                                        print(f"\n-> Utilise BASE=0x{try_base:x} dans offsets.json. Offsets valides.")
                                    sys.exit(0)
        if use_chain_b:
            print("\n-> Chain B échoue: vérifie BASE, UWORLD_LEVELS_ARRAY_OFF, LEVEL_ACTORS_ARRAY_OFF. Jeu en partie?")
        print("\n-> Lance: python3 find_offsets_live.py  (jeu en partie) pour recalculer BASE + offsets.")
        sys.exit(1)
    print("\n-> Offsets look valid. ESP should work.")
    sys.exit(0)


if __name__ == "__main__":
    main()
