#!/usr/bin/env python3
"""
Teste un offset UWorld (ex: UWORLD_PTR_BASE_OFF__TO_TEST) sur le dump du jeu.
Deux chaînes supportées:
  A) UWorld -> PersistentLevel (level_off) -> Cluster (cluster_off) -> Actors (actors_off)
  B) UWorld -> Levels TArray (uworld+0x230) -> premier Level -> Actors TArray (level+0x108)

Usage:
  python3 test_uworld_offset_on_dump.py [chemin_dump]
"""
import os
import sys
import json

DUMP_DEFAULT = os.path.expanduser("~/arc_raiders_coredump")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OFFSETS_PATH = os.path.join(SCRIPT_DIR, "offsets.json")

# Chaîne B: Levels = uworld+0x230 (TArray: Data, Count, Max), Actors = level+0x108 (TArray: Data, Count, Max)
UWORLD_LEVELS_ARRAY_OFF = 0x230   # UWorld->Levels TArray: +0 Data*, +8 Count, +10 Max
LEVEL_ACTORS_ARRAY_OFF = 0x108    # Level->Actors TArray: +0 Data*, +8 Count, +10 Max

def is_valid_ptr(p):
    return p is not None and 0x10000 < p < 0x800000000000


def test_offset_chain_levels(dump, base, uworld_off, label):
    """
    Chaîne B: UWorld -> Levels TArray (uworld+0x230) -> premier Level -> Actors TArray (level+0x108).
    TArray = (Data* 8b, Count 4b, Max 4b) en UE.
    """
    addr_ptr_base = base + uworld_off
    ptr_base = dump.read_u64(addr_ptr_base)
    if not is_valid_ptr(ptr_base):
        print(f"  {label} [chain Levels]: BASE+0x{uworld_off:X} -> ptr_base invalide")
        return None
    uworld = dump.read_u64(ptr_base)
    if not is_valid_ptr(uworld):
        print(f"  {label} [chain Levels]: UWorld invalide")
        return None
    # Levels TArray at uworld+0x230
    levels_data = dump.read_u64(uworld + UWORLD_LEVELS_ARRAY_OFF)
    levels_count = dump.read_u32(uworld + UWORLD_LEVELS_ARRAY_OFF + 8)
    if not is_valid_ptr(levels_data) or levels_count is None or levels_count == 0 or levels_count > 1000:
        print(f"  {label} [chain Levels]: UWorld+0x230 Levels data=0x{(levels_data or 0):x} count={levels_count}")
        return None
    # Premier level = *(LevelsData)
    level = dump.read_u64(levels_data)
    if not is_valid_ptr(level):
        print(f"  {label} [chain Levels]: premier Level invalide (0x{(level or 0):x})")
        return None
    # Actors TArray at level+0x108
    actors_data = dump.read_u64(level + LEVEL_ACTORS_ARRAY_OFF)
    actors_count = dump.read_u32(level + LEVEL_ACTORS_ARRAY_OFF + 8)
    if actors_count is None or actors_count > 50000:
        print(f"  {label} [chain Levels]: Level+0x108 Actors count invalide ({actors_count})")
        return None
    if actors_count > 0 and not is_valid_ptr(actors_data):
        print(f"  {label} [chain Levels]: Actors data invalide (0x{(actors_data or 0):x})")
        return None
    print(f"  {label} [chain Levels]: BASE+0x{uworld_off:X} -> UWorld=0x{uworld:x} Levels={levels_count} Level[0]=0x{level:x} -> {actors_count} acteurs")
    return (uworld, level, actors_count)


def test_offset_on_dump(dump, base, uworld_off, level_off, cluster_off, actors_off, label):
    """Teste un offset UWORLD_PTR_BASE_OFF sur le dump. Retourne (uworld, level, cluster, count) ou None."""
    count_off = actors_off + 8
    addr_ptr_base = base + uworld_off
    ptr_base = dump.read_u64(addr_ptr_base)
    if not is_valid_ptr(ptr_base):
        print(f"  {label}: BASE+0x{uworld_off:X} -> ptr_base=0x{(ptr_base or 0):x} (invalide)")
        return None
    uworld = dump.read_u64(ptr_base)
    if not is_valid_ptr(uworld):
        print(f"  {label}: ptr_base=0x{ptr_base:x} -> UWorld=0x{(uworld or 0):x} (invalide)")
        return None
    level = dump.read_u64(uworld + level_off)
    if not is_valid_ptr(level):
        print(f"  {label}: UWorld=0x{uworld:x} -> Level invalide (0x{(level or 0):x})")
        return None
    cluster = dump.read_u64(level + cluster_off)
    if not is_valid_ptr(cluster):
        print(f"  {label}: Level=0x{level:x} -> Cluster invalide (0x{(cluster or 0):x})")
        return None
    actors_ptr = dump.read_u64(cluster + actors_off)
    count = dump.read_u32(cluster + count_off)
    if count is None or count > 50000:
        print(f"  {label}: count invalide ({count})")
        return None
    if count > 0 and not is_valid_ptr(actors_ptr):
        print(f"  {label}: actors_ptr invalide (0x{(actors_ptr or 0):x})")
        return None
    print(f"  {label}: BASE+0x{uworld_off:X} -> UWorld=0x{uworld:x} Level=0x{level:x} Cluster=0x{cluster:x} -> {count} acteurs")
    return (uworld, level, cluster, count)


def main():
    print("Test UWorld offset sur dump (offsets.json)...", flush=True)
    dump_path = sys.argv[1] if len(sys.argv) > 1 else DUMP_DEFAULT
    if not os.path.exists(dump_path):
        print(f"Dump introuvable: {dump_path}", file=sys.stderr, flush=True)
        print("Indique le chemin d'un dump ARCDUMP1 ou crée-en un.", file=sys.stderr)
        print("Usage: python3 test_uworld_offset_on_dump.py [chemin_dump]", file=sys.stderr)
        sys.exit(1)

    # Charger offsets.json
    offsets = {}
    if os.path.exists(OFFSETS_PATH):
        with open(OFFSETS_PATH) as f:
            offsets = json.load(f)
    base = int(offsets.get("BASE", "0x8940000"), 0)
    level_off = int(offsets.get("PERSISTENT_LEVEL_OFF", "0x128"), 0)
    cluster_off = int(offsets.get("LEVEL_ACTOR_CLUSTER_OFF", "0x138"), 0)
    actors_off = int(offsets.get("LEVEL_ACTOR_CONTAINER_ACTORS_OFF", "0x90"), 0)

    to_test_hex = offsets.get("UWORLD_PTR_BASE_OFF__TO_TEST")
    current_hex = offsets.get("UWORLD_PTR_BASE_OFF")

    sys.path.insert(0, SCRIPT_DIR)
    from arc_dump_read import DumpReader

    print(f"Dump: {dump_path}")
    print(f"BASE: 0x{base:X}")
    print()

    try:
        dump = DumpReader(dump_path)
    except Exception as e:
        print(f"Erreur chargement dump: {e}")
        print("Le fichier doit être au format ARCDUMP1 (magic ARCDUMP1).")
        sys.exit(1)

    current_off = int(current_hex, 0) if current_hex is not None else None
    to_test_off = int(to_test_hex, 0) if to_test_hex is not None else 0xDD29EE8

    # ---- Chaîne A: PersistentLevel -> Cluster -> Actors (offsets.json)
    print("--- Chaîne A: UWorld+0x128 (PersistentLevel) -> Level+0x138 (Cluster) -> Actors+0x90 ---")
    print(f"  Offsets: Level_off=0x{level_off:X}  Cluster_off=0x{cluster_off:X}  Actors_off=0x{actors_off:X}")
    def test_a(off, label):
        return test_offset_on_dump(dump, base, off, level_off, cluster_off, actors_off, label)
    if current_off is not None:
        test_a(current_off, "UWORLD_PTR_BASE_OFF (actuel)")
    test_a(to_test_off, "UWORLD_PTR_BASE_OFF__TO_TEST (0xDD29EE8)")
    print()

    # ---- Chaîne B: Levels TArray (uworld+0x230) -> Level[0] -> Actors (level+0x108)
    print("--- Chaîne B: UWorld+0x230 (Levels TArray) -> Level[0] -> Level+0x108 (Actors TArray) ---")
    def test_b(off, label):
        return test_offset_chain_levels(dump, base, off, label)
    if current_off is not None:
        test_b(current_off, "UWORLD_PTR_BASE_OFF (actuel)")
    test_b(to_test_off, "UWORLD_PTR_BASE_OFF__TO_TEST (0xDD29EE8)")

    print()
    print("Interprétation: si TO_TEST ne marche qu’en chaîne B, ton build utilise Levels[] + Actors à level+0x108.")


if __name__ == "__main__":
    main()
