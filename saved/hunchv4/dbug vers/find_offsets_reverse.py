#!/usr/bin/env python3
"""
Trouver les offsets (surtout UWorld/GWorld) en reverse depuis le binaire.

Méthode : le code exe contient des instructions du type
  mov rax, [rip+disp32]   ; 48 8B 05 xx xx xx xx
qui chargent l'adresse de GWorld depuis la .data. On scanne le dump pour ces
patterns, on déduit l'offset .data (pointeur vers UWorld), puis on valide la
chaîne UWorld -> Level -> Cluster -> Actors.

Usage:
  python3 find_offsets_reverse.py <fichier_dump> [BASE_hex]
  # Ex: python3 find_offsets_reverse.py ~/arc_raiders_coredump
  #     python3 find_offsets_reverse.py ~/arc_raiders_coredump 0x140000000

Nécessite un dump pris EN PARTIE (pas au menu). Sortie : candidats pour
UWORLD_PTR_BASE_OFF et, si trouvé, mise à jour de offsets.json.
Un compte rendu détaillé est écrit dans find_offsets_report.txt (même répertoire).
"""
import struct
import sys
import os
import json
from datetime import datetime

BASE_DEFAULT = 0x140000000

REPORT_FILENAME = "find_offsets_report.txt"


def write_report(dump_path, exe_bases, n_refs, candidates, heap_candidates, valid_candidates, unique, best, outcome, path_json, probed_suggested=None, probed_details=None):
    """Écrit un compte rendu dans find_offsets_report.txt."""
    lines = []
    lines.append("=" * 60)
    lines.append("COMPTE RENDU — find_offsets_reverse.py")
    lines.append("=" * 60)
    lines.append(f"Date / heure : {datetime.now().isoformat()}")
    lines.append(f"Fichier dump : {dump_path}")
    lines.append("")
    lines.append("--- Détection ---")
    lines.append(f"Bases exe détectées (MZ) : {len(exe_bases)}")
    if exe_bases:
        for i, b in enumerate(exe_bases[:15]):
            lines.append(f"  [{i}] 0x{b:x}")
        if len(exe_bases) > 15:
            lines.append(f"  ... et {len(exe_bases) - 15} autres")
    lines.append(f"Références mov [rip+disp32] trouvées : {n_refs}")
    lines.append(f"Candidats (chaîne UWorld valide) : {len(candidates)}")
    if heap_candidates:
        lines.append(f"Dont depuis le heap : {len(heap_candidates)}")
    lines.append("")
    lines.append("--- Résultat ---")
    lines.append(outcome)
    lines.append("")
    if unique:
        lines.append("--- Top candidats (tri par nombre d'acteurs) ---")
        for i, c in enumerate(unique[:20]):
            base_used = c.get("BASE_USED", 0)
            lines.append(f"  {i+1}. UWORLD_PTR_BASE_OFF=0x{c['UWORLD_PTR_BASE_OFF']:X}  base_used=0x{base_used:x}  "
                        f"level_off=0x{c['level_off']:x}  cluster_off=0x{c['cluster_off']:x}  actors={c['actors_count']}")
        lines.append("")
    if best:
        lines.append("--- Candidat retenu (écrit dans offsets.json) ---")
        lines.append(f"  UWORLD_PTR_BASE_OFF = 0x{best['UWORLD_PTR_BASE_OFF']:X}")
        lines.append(f"  BASE_USED          = 0x{best.get('BASE_USED', 0):x}")
        lines.append(f"  PERSISTENT_LEVEL_OFF   = 0x{best['level_off']:x}")
        lines.append(f"  LEVEL_ACTOR_CLUSTER_OFF = 0x{best['cluster_off']:x}")
        if best.get("actors_off") is not None:
            lines.append(f"  LEVEL_ACTOR_CONTAINER_ACTORS_OFF = 0x{best['actors_off']:x}")
        lines.append(f"  Nombre d'acteurs (dans le dump) : {best['actors_count']}")
        lines.append("")
    if probed_suggested or probed_details:
        lines.append("--- Offsets probés (structures acteur, exploitables pour l'ESP) ---")
        lines.append("  Sondage sur les acteurs du dump : offset suggéré, nombre d'acteurs valides, total acteurs.")
        for (name, off, score, total) in (probed_details or []):
            lines.append(f"  {name} = 0x{off:x}  (valide sur {score}/{total} acteurs)")
        if probed_suggested:
            lines.append("  Ces valeurs sont écrites dans offsets.json.")
        lines.append("")
    lines.append("--- Fichier offsets.json ---")
    lines.append(f"  Chemin : {path_json}")
    lines.append("  Vérification : lancer  python3 offset_validator.py  (jeu en partie + driver).")
    lines.append("")
    lines.append("=" * 60)
    report_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), REPORT_FILENAME)
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print(f"\nCompte rendu écrit : {report_path}")
    except Exception as e:
        print(f"\nImpossible d'écrire le compte rendu : {e}")

# Offsets de structure (Unreal) – on teste plusieurs si le build a changé
LEVEL_OFFS = [0x118, 0x120, 0x128, 0x130, 0x138, 0x140, 0x148, 0x150, 0x158]
CLUSTER_OFFS = [0x130, 0x138, 0x140, 0x148, 0x150, 0x158, 0x160, 0x168, 0x170]
# TArray: ptr puis count (souvent +0 et +8)
ACTORS_OFF = 0x90
COUNT_OFF = 0x98
# Variantes TArray
ACTORS_OFF_ALT = 0x88
COUNT_OFF_ALT = 0x90
TARRAY_VARIANTS = [(0x80, 0x88), (0x88, 0x90), (0x90, 0x98), (0x98, 0xA0)]
MAX_ACTORS_ACCEPT = 100000  # assouplir (menu = 0, grosse map = beaucoup)

# Plages pour sonder les offsets acteur (Unreal / Arc Raiders)
PROBE_ROOT_OFFS = list(range(0x200, 0x2A0, 8))      # ROOT_COMPONENT_OFF
PROBE_POS_OFFS = list(range(0x280, 0x2E0, 8))       # POS_OFF dans RootComponent
PROBE_CDO_OFFS = list(range(0xA0, 0xC0, 8))         # CLASS_DEFAULT_OBJECT_OFF (FName)
PROBE_HEALTH_OFFS = list(range(0xD00, 0xD60, 8))   # HEALTH_COMPONENT_OFF
PROBE_MESH_OFFS = list(range(0x418, 0x460, 8))     # MESH_COMPONENT_OFF
PROBE_EMBARK_MESH_OFFS = list(range(0x7E0, 0x810, 8))  # EMBARK_MESH_OFF (autre mesh)
PROBE_PLAYERSTATE_OFFS = list(range(0x3B0, 0x3E0, 8))  # PLAYER_STATE_OFF
PROBE_ARMOR_OFFS = list(range(0x140, 0x200, 8))    # dans HealthComponent
PROBE_CACHED_HEALTH_OFFS = list(range(0x500, 0x700, 0x10))  # current health dans HealthComponent
EACTOR_KNOWN = {0x010E0000, 0x00080000, 0x000A0000, 0x000C0000, 0x010A0000}  # player, chest, bot, loot, target


def load_dump(path):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from arc_dump_read import DumpReader
    return DumpReader(path)


def find_exe_bases_in_dump(dump):
    """Retourne des adresses de départ possibles pour l'exe (régions qui commencent par MZ)."""
    bases = []
    for start, end, file_off in dump.regions:
        if end - start < 64:
            continue
        data = dump.read(start, 4)
        if data and data[:2] == b"MZ":
            bases.append(start)
    return bases


def is_valid_ptr(p):
    return p is not None and 0x10000 < p < 0x800000000000


def check_chain(dump, base, uworld, level_off, cluster_off, actors_off=ACTORS_OFF, count_off=COUNT_OFF, max_actors=MAX_ACTORS_ACCEPT):
    """Retourne (level, cluster, count) si la chaîne est valide, sinon None."""
    if not is_valid_ptr(uworld):
        return None
    level = dump.read_u64(uworld + level_off)
    if not is_valid_ptr(level):
        return None
    cluster = dump.read_u64(level + cluster_off)
    if not is_valid_ptr(cluster):
        return None
    actors_ptr = dump.read_u64(cluster + actors_off)
    count = dump.read_u32(cluster + count_off)
    if count is None or count > max_actors:
        return None
    if count > 0 and not is_valid_ptr(actors_ptr):
        return None
    return (level, cluster, count)


def pattern_to_bytes(pat_str):
    out = []
    for part in pat_str.split():
        part = part.strip()
        if part in ("?", "??"):
            out.append(None)
        else:
            out.append(int(part, 16))
    return out


# Patterns mov reg, [rip+disp32] (disp32 à 3:7) – GWorld souvent chargé comme ça
MOV_RIP_PATTERNS = [
    "48 8B 05 ?? ?? ?? ??",  # mov rax, [rip+disp]
    "48 8B 0D ?? ?? ?? ??",  # mov rcx, [rip+disp]
    "4C 8B 05 ?? ?? ?? ??",  # mov r8, [rip+disp]
    "4C 8B 0D ?? ?? ?? ??",  # mov r9, [rip+disp]
    "48 8B 15 ?? ?? ?? ??",  # mov rdx, [rip+disp]
]


def find_mov_rip_refs(dump, base, region_start=None, region_end=None, pattern="48 8B 05 ?? ?? ?? ??", max_hits=15000):
    """
    Trouve les adresses où le pattern apparaît. Pour chaque hit: target_addr = rip+7+disp32.
    Retourne [(instr_addr, target_addr, offset_from_base, base_used), ...]
    base_used = base pour ce hit (pour offset_from_base = target_addr - base_used).
    Si region_start/end sont None, scanne toutes les régions (plafonnées par région).
    """
    pattern_b = pattern_to_bytes(pattern)
    hits = []
    for start, end, file_off in dump.regions:
        if region_start is not None and region_end is not None and (end <= region_start or start >= region_end):
            continue
        size = end - start
        to_read = min(size, 8 * 1024 * 1024)  # 8 MB max par région (suffit pour .text)
        with open(dump.path, "rb") as f:
            f.seek(file_off)
            data = f.read(to_read)
        for i in range(len(data) - len(pattern_b) + 1):
            if not all(p is None or data[i + j] == p for j, p in enumerate(pattern_b)):
                continue
            instr_addr = start + i
            disp32 = struct.unpack("<i", data[i + 3 : i + 7])[0]
            target_addr = instr_addr + 7 + disp32
            use_base = base if (region_start is not None and region_end is not None) else start
            offset_from_base = target_addr - use_base
            if 0 < offset_from_base <= 0x10000000:  # large plage
                hits.append((instr_addr, target_addr, offset_from_base, use_base))
            if len(hits) >= max_hits:
                return hits
    return hits


def find_all_refs_all_bases(dump, exe_bases, max_refs_per_base=5000):
    """Pour chaque base exe, trouve les refs (tous patterns). Retourne [(instr, target, off, base), ...] sans doublon target_addr."""
    seen_targets = set()
    out = []
    for base in exe_bases:
        region_end = base + 0x800000
        for pat in MOV_RIP_PATTERNS:
            refs = find_mov_rip_refs(dump, base, base, region_end, pat, max_hits=max_refs_per_base)
            for (instr_addr, target_addr, offset_from_base, use_base) in refs:
                if target_addr not in seen_targets:
                    seen_targets.add(target_addr)
                    out.append((instr_addr, target_addr, offset_from_base, use_base))
            if len(out) >= 25000:
                return out
    return out


def probe_actor_offsets(dump, uworld, level_off, cluster_off, actors_off, count_off, max_actors=80):
    """
    À partir d'une chaîne UWorld valide, lit les acteurs du dump et sonde des plages
    d'offsets pour ROOT_COMPONENT, POS, CLASS_DEFAULT_OBJECT, HEALTH, MESH, etc.
    Retourne (suggested_dict, details_list) pour le rapport et éventuellement offsets.json.
    """
    level = dump.read_u64(uworld + level_off)
    cluster = dump.read_u64(level + cluster_off) if level else None
    if not is_valid_ptr(cluster):
        return {}, []
    actors_ptr = dump.read_u64(cluster + actors_off)
    count = dump.read_u32(cluster + count_off)
    if not is_valid_ptr(actors_ptr) or count is None or count == 0:
        return {}, []
    count = min(count, max_actors)
    buf = dump.read(actors_ptr, count * 8)
    if not buf or len(buf) < count * 8:
        return {}, []
    actors = []
    for i in range(count):
        ptr = struct.unpack_from("<Q", buf, i * 8)[0]
        if is_valid_ptr(ptr):
            actors.append(ptr)
    if not actors:
        return {}, []

    def score_root(off):
        n = 0
        for a in actors:
            root = dump.read_u64(a + off)
            if is_valid_ptr(root):
                n += 1
        return n

    def score_pos(off, root_off=0x220):
        n = 0
        for a in actors:
            root = dump.read_u64(a + root_off)
            if not is_valid_ptr(root):
                continue
            data = dump.read(root + off, 24)
            if data and len(data) == 24:
                x, y, z = struct.unpack("<3d", data)
                if all(abs(v) < 100000 and abs(v) > 1e-10 for v in (x, y, z)):
                    n += 1
        return n

    def score_cdo(off):
        n = 0
        for a in actors:
            v = dump.read_u32(a + off)
            if v is not None and (v & 0xFFFF0000) in EACTOR_KNOWN:
                n += 1
        return n

    def score_ptr_in_actor(off, name):
        n = 0
        for a in actors:
            p = dump.read_u64(a + off)
            if is_valid_ptr(p):
                n += 1
        return n

    suggested = {}
    details = []

    best_root = max(PROBE_ROOT_OFFS, key=score_root)
    sc = score_root(best_root)
    if sc > 0:
        suggested["ROOT_COMPONENT_OFF"] = best_root
        details.append(("ROOT_COMPONENT_OFF", best_root, sc, len(actors)))

    best_pos = max(PROBE_POS_OFFS, key=lambda o: score_pos(o, best_root))
    sc = score_pos(best_pos, best_root)
    if sc > 0:
        suggested["POS_OFF"] = best_pos
        details.append(("POS_OFF", best_pos, sc, len(actors)))

    best_cdo = max(PROBE_CDO_OFFS, key=score_cdo)
    sc = score_cdo(best_cdo)
    if sc > 0:
        suggested["CLASS_DEFAULT_OBJECT_OFF"] = best_cdo
        details.append(("CLASS_DEFAULT_OBJECT_OFF", best_cdo, sc, len(actors)))

    for (name, offs) in [
        ("HEALTH_COMPONENT_OFF", PROBE_HEALTH_OFFS),
        ("MESH_COMPONENT_OFF", PROBE_MESH_OFFS),
        ("EMBARK_MESH_OFF", PROBE_EMBARK_MESH_OFFS),
        ("PLAYER_STATE_OFF", PROBE_PLAYERSTATE_OFFS),
    ]:
        best_off = max(offs, key=lambda o: score_ptr_in_actor(o, name))
        sc = score_ptr_in_actor(best_off, name)
        if sc > 0:
            suggested[name] = best_off
            details.append((name, best_off, sc, len(actors)))

    # Sonder dans HealthComponent (armure / vie) : acteurs avec health_comp valide
    health_off = suggested.get("HEALTH_COMPONENT_OFF")
    if health_off and score_ptr_in_actor(health_off, "") > 0:
        def score_health_float(off, comp_off=health_off):
            n = 0
            for a in actors:
                comp = dump.read_u64(a + comp_off)
                if not is_valid_ptr(comp):
                    continue
                data = dump.read(comp + off, 8)
                if data and len(data) == 8:
                    v = struct.unpack("<d", data)[0]
                    if 0 <= v <= 500 and v == v:  # finite
                        n += 1
            return n
        for (name, offs) in [("ARMOR_OFF", PROBE_ARMOR_OFFS), ("CACHED_HEALTH_OFF", PROBE_CACHED_HEALTH_OFFS)]:
            best_h = max(offs, key=score_health_float)
            sc = score_health_float(best_h)
            if sc > 0:
                suggested[name] = best_h
                details.append((name, best_h, sc, len(actors)))

    return suggested, details


def scan_heap_for_uworld(dump, max_tries=40000, sample_step=65536):
    """
    Scan des régions type heap: on lit des u64 alignés, si ça ressemble à un ptr
    on teste comme UWorld (chaîne Level/Cluster/Actors). Pas d'offset exe, mais exploitable.
    """
    candidates = []
    tried = 0
    for start, end, file_off in dump.regions:
        size = end - start
        if size < 1024 * 1024 or size > 350 * 1024 * 1024:
            continue
        if start < 0x1000000 or start > 0x7FF00000000:
            continue
        step = max(4096, min(sample_step, size // 256))
        with open(dump.path, "rb") as f:
            pos = start
            while pos < end and tried < max_tries:
                f.seek(file_off + (pos - start))
                data = f.read(8)
                if len(data) != 8:
                    break
                uworld = struct.unpack("<Q", data)[0]
                if not is_valid_ptr(uworld):
                    pos += step
                    tried += 1
                    continue
                for level_off in LEVEL_OFFS:
                    for cluster_off in CLUSTER_OFFS:
                        for (aoff, coff) in TARRAY_VARIANTS:
                            result = check_chain(dump, 0, uworld, level_off, cluster_off, aoff, coff)
                            if result is not None:
                                level, cluster, count = result
                                candidates.append({
                                    "UWORLD_PTR_BASE_OFF": 0,
                                    "BASE_USED": 0,
                                    "instr_addr": 0,
                                    "uworld": uworld,
                                    "level_off": level_off,
                                    "cluster_off": cluster_off,
                                    "actors_off": aoff,
                                    "count_off": coff,
                                    "actors_count": count,
                                    "from_heap": True,
                                    "heap_region_start": start,
                                })
                                return candidates
                pos += step
                tried += 1
        if tried >= max_tries:
            break
    return candidates


def find_refs_all_regions(dump, max_region_mb=24, max_total_hits=30000):
    """Scanne toutes les régions (taille <= max_region_mb) pour les patterns. Retourne [(instr, target, off, base), ...]."""
    seen_targets = set()
    out = []
    for start, end, file_off in dump.regions:
        size = end - start
        if size > max_region_mb * 1024 * 1024 or size < 8:
            continue
        to_read = min(size, max_region_mb * 1024 * 1024)
        with open(dump.path, "rb") as f:
            f.seek(file_off)
            data = f.read(to_read)
        for pat in MOV_RIP_PATTERNS:
            pattern_b = pattern_to_bytes(pat)
            for i in range(len(data) - len(pattern_b) + 1):
                if not all(p is None or data[i + j] == p for j, p in enumerate(pattern_b)):
                    continue
                instr_addr = start + i
                disp32 = struct.unpack("<i", data[i + 3 : i + 7])[0]
                target_addr = instr_addr + 7 + disp32
                if target_addr in seen_targets:
                    continue
                offset_from_base = target_addr - start
                if 0 < offset_from_base <= 0x10000000:
                    seen_targets.add(target_addr)
                    out.append((instr_addr, target_addr, offset_from_base, start))
                if len(out) >= max_total_hits:
                    return out
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    dump_path = os.path.expanduser(sys.argv[1])
    args = [a for a in sys.argv[2:] if a not in ("--debug", "-d")]
    base = int(args[0], 0) if args else BASE_DEFAULT
    debug = "--debug" in sys.argv or "-d" in sys.argv

    if not os.path.exists(dump_path):
        print(f"Fichier introuvable: {dump_path}")
        sys.exit(1)

    print(f"Chargement du dump: {dump_path}")
    dump = load_dump(dump_path)

    # Détecter les bases exe possibles (régions avec header MZ)
    exe_bases = find_exe_bases_in_dump(dump)
    if exe_bases:
        print(f"Bases exe détectées dans le dump: {[hex(b) for b in exe_bases[:5]]}")
    if base not in exe_bases and exe_bases:
        base = exe_bases[0]
        print(f"Utilisation de la base: 0x{base:x}")
    else:
        print(f"Base exe: 0x{base:x}")

    # 1) Références sur TOUTES les bases exe + tous les patterns mov [rip+disp32]
    refs = []
    # Limiter à 12 bases (les premières = souvent le jeu principal sous Wine)
    exe_bases_scan = exe_bases[:12] if exe_bases else []
    if exe_bases_scan:
        print(f"\nScan des bases exe ({len(exe_bases_scan)} bases, 5 patterns mov [rip+disp32])...")
        refs = find_all_refs_all_bases(dump, exe_bases_scan)
        print(f"  -> {len(refs)} références uniques (target_addr)")
    if len(refs) == 0:
        refs = find_mov_rip_refs(dump, base, base, base + 0x800000)
        print(f"  -> {len(refs)} refs (fallback)")

    # 2) Valider chaque ref: ptr_value = read(target_addr), uworld = read(ptr_value) ou ptr_value
    candidates = []
    n_with_ptr = 0
    for idx, (instr_addr, target_addr, offset_from_base, base_used) in enumerate(refs):
        if idx > 0 and idx % 5000 == 0:
            print(f"  Validation refs {idx}/{len(refs)} (candidats: {len(candidates)}, ptr non-null: {n_with_ptr})...")
        ptr_value = dump.read_u64(target_addr)
        if not ptr_value:
            continue
        n_with_ptr += 1
        uworld = dump.read_u64(ptr_value) if is_valid_ptr(ptr_value) else None
        if not uworld and is_valid_ptr(ptr_value):
            uworld = ptr_value
        if not uworld:
            continue
        for level_off in LEVEL_OFFS:
            for cluster_off in CLUSTER_OFFS:
                for (aoff, coff) in TARRAY_VARIANTS:
                    result = check_chain(dump, base_used, uworld, level_off, cluster_off, aoff, coff)
                    if result is not None:
                        level, cluster, count = result
                        candidates.append({
                            "UWORLD_PTR_BASE_OFF": offset_from_base,
                            "BASE_USED": base_used,
                            "instr_addr": instr_addr,
                            "uworld": uworld,
                            "level_off": level_off,
                            "cluster_off": cluster_off,
                            "actors_off": aoff,
                            "count_off": coff,
                            "actors_count": count,
                        })
                        break
                if candidates and candidates[-1]["instr_addr"] == instr_addr:
                    break
            if candidates and candidates[-1]["instr_addr"] == instr_addr:
                break
        if len(candidates) >= 500:
            break

    # 3) Même avec des candidats, essayer le heap pour un éventuel UWorld avec plus d'acteurs (dump en jeu)
    n_from_refs = len(candidates)
    print("\nEssai scan heap (recherche UWorld avec plus d'acteurs)...")
    heap_cands = scan_heap_for_uworld(dump, max_tries=60000, sample_step=32768)
    if heap_cands:
        best_ref_actors = max((c["actors_count"] for c in candidates), default=0)
        for h in heap_cands:
            if h["actors_count"] > best_ref_actors:
                candidates.append(h)
                print(f"  -> Heap: UWorld 0x{h['uworld']:x} actors={h['actors_count']} (mieux que refs)")
    if not candidates and not heap_cands:
        print("  (aucun UWorld trouvé en heap)")

    # 4) Sinon scanner régions (DLLs) pour refs
    if not candidates and len(refs) > 0:
        print("\nScan de toutes les régions (DLLs)...")
        refs_global = find_refs_all_regions(dump, max_region_mb=16, max_total_hits=15000)
        print(f"  -> {len(refs_global)} refs")
        for instr_addr, target_addr, offset_from_base, base_used in refs_global:
            ptr_value = dump.read_u64(target_addr)
            if not ptr_value:
                continue
            uworld = dump.read_u64(ptr_value) if is_valid_ptr(ptr_value) else None
            if not uworld and is_valid_ptr(ptr_value):
                uworld = ptr_value
            if not uworld:
                continue
            for level_off in LEVEL_OFFS:
                for cluster_off in CLUSTER_OFFS:
                    for (aoff, coff) in TARRAY_VARIANTS:
                        result = check_chain(dump, base_used, uworld, level_off, cluster_off, aoff, coff)
                        if result is not None:
                            level, cluster, count = result
                            candidates.append({
                                "UWORLD_PTR_BASE_OFF": offset_from_base,
                                "BASE_USED": base_used,
                                "instr_addr": instr_addr,
                                "uworld": uworld,
                                "level_off": level_off,
                                "cluster_off": cluster_off,
                                "actors_off": aoff,
                                "count_off": coff,
                                "actors_count": count,
                            })
                            break
                    if candidates and candidates[-1]["instr_addr"] == instr_addr:
                        break
                if candidates and candidates[-1]["instr_addr"] == instr_addr:
                    break
            if len(candidates) >= 500:
                break

    # Mode debug: pourquoi la 1ère ref échoue
    if debug and not candidates and refs:
        r = refs[0]
        instr_addr, target_addr = r[0], r[1]
        ptr_value = dump.read_u64(target_addr)
        uworld = dump.read_u64(ptr_value) if ptr_value and is_valid_ptr(ptr_value) else ptr_value
        pv_hex = f"0x{ptr_value:x}" if ptr_value else "0"
        uw_hex = f"0x{uworld:x}" if uworld else "0"
        print(f"  [debug] 1ère ref: target_addr=0x{target_addr:x} -> ptr_value={pv_hex} uworld={uw_hex}")
        if uworld:
            for level_off in LEVEL_OFFS[:2]:
                level = dump.read_u64(uworld + level_off)
                for cluster_off in CLUSTER_OFFS[:2]:
                    cluster = dump.read_u64(level + cluster_off) if level else None
                    ap = dump.read_u64(cluster + ACTORS_OFF) if cluster else None
                    cnt = dump.read_u32(cluster + COUNT_OFF) if cluster else None
                    print(f"    L=0x{level_off:x} C=0x{cluster_off:x} -> level={level:x if level else 0} cluster={cluster:x if cluster else 0} count={cnt}")

    heap_candidates = [c for c in candidates if c.get("from_heap")]
    valid_candidates = [c for c in candidates if not c.get("from_heap") and 0 < c["UWORLD_PTR_BASE_OFF"] <= 0x10000000]
    path_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offsets.json")

    if heap_candidates:
        best = heap_candidates[0]
        print("\n--- UWorld trouvé en heap (exploitable dans ce dump) ---")
        print(f"  UWorld = 0x{best['uworld']:x}  level_off=0x{best['level_off']:x} cluster_off=0x{best['cluster_off']:x} actors={best['actors_count']}")
        print("  Offsets de structure utilisables: PERSISTENT_LEVEL_OFF, LEVEL_ACTOR_CLUSTER_OFF (et TArray si différent).")
        print("  Pas d'offset exe (GWorld) → pour le jeu en live utilise find_offsets_live.py (jeu en partie + driver).")
        if best["level_off"] != 0x130 or best["cluster_off"] != 0x148:
            try:
                with open(path_json) as f:
                    data = json.load(f)
                if best["level_off"] != 0x130:
                    data["PERSISTENT_LEVEL_OFF"] = f"0x{best['level_off']:x}"
                if best["cluster_off"] != 0x148:
                    data["LEVEL_ACTOR_CLUSTER_OFF"] = f"0x{best['cluster_off']:x}"
                with open(path_json, "w") as f:
                    json.dump(data, f, indent=2)
                print(f"  -> offsets.json mis à jour (Level/Cluster).")
            except Exception as e:
                print(f"  (offsets.json non mis à jour: {e})")
        write_report(dump_path, exe_bases or [], len(refs), candidates, heap_candidates, valid_candidates,
                    [], best, "UWorld trouvé en heap. Pas d'offset exe (GWorld). Utiliser find_offsets_live.py en jeu.", path_json)
        sys.exit(0)

    if not valid_candidates:
        print("\nAucune chaîne UWorld valide trouvée (refs code + heap).")
        print("  - Dump pris au menu ou .data vide (Proton) → find_offsets_live.py (jeu en partie).")
        print("  - Reverse manuel: REVERSE_OFFSETS.md.")
        write_report(dump_path, exe_bases or [], len(refs), candidates, heap_candidates, valid_candidates,
                    [], None, "Aucune chaîne UWorld valide. Dump au menu ou .data vide (Proton).", path_json)
        sys.exit(1)

    # Dédupliquer par (offset, level_off, cluster_off)
    seen = set()
    unique = []
    for c in valid_candidates:
        key = (c["UWORLD_PTR_BASE_OFF"], c["level_off"], c["cluster_off"])
        if key not in seen:
            seen.add(key)
            unique.append(c)

    # Préférer un candidat avec actors > 0 (plus plausible en partie)
    unique.sort(key=lambda c: (-c["actors_count"], c["UWORLD_PTR_BASE_OFF"]))

    print("\n--- Candidats UWorld (depuis le code) ---")
    for c in unique[:10]:
        base_used = c.get("BASE_USED", base)
        print(f"  UWORLD_PTR_BASE_OFF=0x{c['UWORLD_PTR_BASE_OFF']:X} (base_used=0x{base_used:x}) "
              f"level_off=0x{c['level_off']:x} cluster_off=0x{c['cluster_off']:x} actors={c['actors_count']}")

    best = unique[0]
    off_hex = f"0x{best['UWORLD_PTR_BASE_OFF']:X}"
    path_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "offsets.json")
    with open(path_json) as f:
        data = json.load(f)
    data["UWORLD_PTR_BASE_OFF"] = off_hex
    data["PERSISTENT_LEVEL_OFF"] = f"0x{best['level_off']:x}"
    data["LEVEL_ACTOR_CLUSTER_OFF"] = f"0x{best['cluster_off']:x}"
    if best.get("actors_off") is not None and best.get("actors_off") != 0x90:
        data["LEVEL_ACTOR_CONTAINER_ACTORS_OFF"] = f"0x{best['actors_off']:x}"
    base_used = best.get("BASE_USED")
    if base_used is not None and base_used != BASE_DEFAULT:
        data["BASE"] = f"0x{base_used:x}"

    # Sonder les structures acteur pour trouver plus d'offsets exploitables
    probed_suggested, probed_details = {}, []
    uworld = best.get("uworld")
    if uworld and is_valid_ptr(uworld):
        print("\nSondage des structures acteur (ROOT, POS, CDO, HEALTH, MESH, PLAYER_STATE)...")
        probed_suggested, probed_details = probe_actor_offsets(
            dump, uworld, best["level_off"], best["cluster_off"],
            best.get("actors_off", ACTORS_OFF), best.get("count_off", COUNT_OFF),
        )
        for name, off in probed_suggested.items():
            data[name] = f"0x{off:x}"
            print(f"  -> {name} = 0x{off:x}")
        if probed_details:
            print(f"  (détail dans {REPORT_FILENAME})")

    with open(path_json, "w") as f:
        json.dump(data, f, indent=2)
    print(f"\n-> offsets.json mis à jour : UWORLD_PTR_BASE_OFF={off_hex}")
    if base_used is not None and base_used != BASE_DEFAULT:
        print(f"   BASE=0x{base_used:x} (module dans le dump). À l'exécution, utilise la base réelle du processus si différent.")
    print("   Lance: python3 offset_validator.py (jeu en partie) pour confirmer.")
    write_report(dump_path, exe_bases or [], len(refs), candidates, heap_candidates, valid_candidates,
                 unique, best, "offsets.json mis à jour avec le meilleur candidat (tri par nombre d'acteurs).", path_json,
                 probed_suggested=probed_suggested, probed_details=probed_details)


if __name__ == "__main__":
    main()
