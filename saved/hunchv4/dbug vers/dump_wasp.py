#!/usr/bin/env python3
"""
Complete Wasp Actor Dump - find ALL hitpoint data
"""
import struct
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arc_mem_client import ArcMemClient

BASE = 0x140000000
UWORLD_PTR_BASE_OFF = 0xDD0FA88   # same as mem_server (from Offsets/last_offsets)

def is_valid_ptr(p):
    return 0x100000 < p < 0x800000000000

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

def main():
    print("[*] Finding game...")
    pid = find_game_pid()
    if not pid:
        print("[-] Game not found!")
        return
    print(f"[+] Game PID: {pid}")

    mem = ArcMemClient()
    if not mem.ping():
        print("[-] arc_mem not loaded!")
        return
    mem.set_target(pid)
    print("[+] Connected to arc_mem")

    # Get UWorld
    uworld_ptr_base = struct.unpack('<Q', mem.read_memory(BASE + UWORLD_PTR_BASE_OFF, 8))[0]
    uworld = struct.unpack('<Q', mem.read_memory(uworld_ptr_base, 8))[0]
    print(f"[+] UWorld: 0x{uworld:x}")

    # Get player position for distance calc
    # Simplified - just scan for bots

    # World->Levels (TArray) at 0x278 from SDK
    levels_ptr = struct.unpack('<Q', mem.read_memory(uworld + 0x278, 8))[0]
    levels_count = struct.unpack('<I', mem.read_memory(uworld + 0x280, 4))[0]

    print(f"[*] Scanning {levels_count} levels for BOT_WASP...")

    EACTOR_ARC_WASP = 0x000A0000
    wasps_found = []

    for lvl_idx in range(min(levels_count, 50)):
        level = struct.unpack('<Q', mem.read_memory(levels_ptr + lvl_idx * 8, 8))[0]
        if not is_valid_ptr(level):
            continue

        cluster = struct.unpack('<Q', mem.read_memory(level + 0x148, 8))[0]
        if not is_valid_ptr(cluster):
            continue
        actors_ptr = struct.unpack('<Q', mem.read_memory(cluster + 0x90, 8))[0]
        actors_count = struct.unpack('<I', mem.read_memory(cluster + 0x98, 4))[0]

        if not is_valid_ptr(actors_ptr) or actors_count < 1 or actors_count > 5000:
            continue

        for i in range(min(actors_count, 2000)):
            actor = struct.unpack('<Q', mem.read_memory(actors_ptr + i * 8, 8))[0]
            if not is_valid_ptr(actor):
                continue

            # Check CDO
            cdo = struct.unpack('<I', mem.read_memory(actor + 0xB0, 4))[0]
            if (cdo & 0xFFFF0000) == EACTOR_ARC_WASP:
                wasps_found.append(actor)

    print(f"[+] Found {len(wasps_found)} Wasps")

    if not wasps_found:
        print("[-] No wasps found! Go near some drones.")
        return

    # Dump first wasp completely
    wasp = wasps_found[0]
    print(f"\n{'='*80}")
    print(f"COMPLETE WASP DUMP @ 0x{wasp:x}")
    print(f"{'='*80}\n")

    # Dump entire actor (0x0000 - 0x2000)
    print("=== ACTOR MEMORY (0x0000 - 0x2000) ===\n")

    for chunk_start in range(0, 0x2000, 0x200):
        data = mem.read_memory(wasp + chunk_start, 0x200)
        if not data:
            continue

        print(f"--- Offset 0x{chunk_start:04x} - 0x{chunk_start + 0x200:04x} ---")

        for off in range(0, len(data), 8):
            abs_off = chunk_start + off
            val = struct.unpack_from('<Q', data, off)[0]

            # Check if valid pointer
            ptr_mark = ""
            if is_valid_ptr(val):
                ptr_mark = " <-- PTR"

            # Check if looks like world coordinate (float or double)
            f64 = struct.unpack_from('<d', data, off)[0]
            f32_1 = struct.unpack_from('<f', data, off)[0]
            f32_2 = struct.unpack_from('<f', data, off + 4)[0] if off + 4 < len(data) else 0

            coord_mark = ""
            if 50000 < abs(f64) < 1000000:
                coord_mark = f" [COORD? d={f64:.1f}]"
            elif 50000 < abs(f32_1) < 1000000:
                coord_mark = f" [COORD? f1={f32_1:.1f}]"
            elif 50000 < abs(f32_2) < 1000000:
                coord_mark = f" [COORD? f2={f32_2:.1f}]"

            # Only print interesting lines
            if ptr_mark or coord_mark or val != 0:
                print(f"+0x{abs_off:04x}: 0x{val:016x}{ptr_mark}{coord_mark}")

        print()

    # Now follow interesting pointers and dump them too
    print("\n=== FOLLOWING KEY POINTERS ===\n")

    # Root Component (Actor->RootComponent at 0x228 from SDK)
    root_comp = struct.unpack('<Q', mem.read_memory(wasp + 0x228, 8))[0]
    if is_valid_ptr(root_comp):
        print(f"\n--- RootComponent @ 0x{root_comp:x} (actor+0x228) ---")
        rc_data = mem.read_memory(root_comp, 0x400)
        if rc_data:
            for off in range(0, len(rc_data), 8):
                val = struct.unpack_from('<Q', rc_data, off)[0]
                f64 = struct.unpack_from('<d', rc_data, off)[0]

                mark = ""
                if is_valid_ptr(val):
                    mark = " <-- PTR"
                if 50000 < abs(f64) < 1000000:
                    mark += f" [COORD d={f64:.1f}]"

                if mark or (off >= 0x240 and off <= 0x280):  # Position area
                    print(f"  +0x{off:03x}: 0x{val:016x}{mark}")

    # Find SkeletalMeshComponent - scan common offsets and OwnedComponents
    print("\n--- Looking for SkeletalMeshComponent ---")

    # Try direct offsets first
    mesh_offsets = [0x430, 0x438, 0x440, 0x448, 0x3c0, 0x3c8, 0x7E8, 0x7F0]
    skel_mesh = None

    for moff in mesh_offsets:
        mesh = struct.unpack('<Q', mem.read_memory(wasp + moff, 8))[0]
        if is_valid_ptr(mesh) and mesh > 0x100000000:
            # Check if this looks like a USceneComponent (has position data)
            mesh_data = mem.read_memory(mesh, 0x300)
            if mesh_data:
                # Check for world coords at 0x248 (ComponentToWorld translation)
                test_x = struct.unpack_from('<d', mesh_data, 0x248)[0] if len(mesh_data) > 0x250 else 0
                if 10000 < abs(test_x) < 10000000:
                    print(f"  Found mesh-like component at actor+0x{moff:x} -> 0x{mesh:x}")
                    skel_mesh = mesh
                    break

    # Also check the component in TArray at 0x02e0 (OwnedComponents) index 2
    arr_data = mem.read_memory(wasp + 0x02e0, 16)
    if arr_data:
        arr_ptr = struct.unpack('<Q', arr_data[:8])[0]
        if is_valid_ptr(arr_ptr):
            # Read component pointers
            comps = mem.read_memory(arr_ptr, 32)
            if comps:
                for i in range(4):
                    comp = struct.unpack_from('<Q', comps, i * 8)[0]
                    if is_valid_ptr(comp) and comp != root_comp:
                        comp_data = mem.read_memory(comp, 0x300)
                        if comp_data and len(comp_data) > 0x250:
                            test_x = struct.unpack_from('<d', comp_data, 0x248)[0]
                            if 10000 < abs(test_x) < 10000000:
                                print(f"  Found component [{i}] at 0x{comp:x} with world coords")
                                if not skel_mesh:
                                    skel_mesh = comp

    if skel_mesh:
        print(f"\n--- SkeletalMeshComponent @ 0x{skel_mesh:x} ---")
        mesh_data = mem.read_memory(skel_mesh, 0x800)
        if mesh_data:
            # Look for BoneSpaceTransforms array (TArray<FTransform>)
            # Usually around 0x600-0x700 in SkeletalMeshComponent
            for off in range(0x400, min(0x700, len(mesh_data) - 16), 8):
                ptr = struct.unpack_from('<Q', mesh_data, off)[0]
                next_val = struct.unpack_from('<Q', mesh_data, off + 8)[0]
                count = next_val & 0xFFFFFFFF
                cap = (next_val >> 32) & 0xFFFFFFFF

                # Look for TArray with reasonable bone count (5-50 bones)
                if is_valid_ptr(ptr) and 5 <= count <= 100 and count <= cap <= 200:
                    print(f"  +0x{off:03x}: Potential bone array ptr=0x{ptr:x} count={count}")

                    # Each FTransform is 0x60 bytes (quat + translation + scale = 32+24+24)
                    # But ComponentSpaceTransforms are often 0x30 bytes each
                    bone_data = mem.read_memory(ptr, min(count * 0x60, 0x800))
                    if bone_data:
                        print(f"  Dumping first 5 bone transforms:")
                        for bi in range(min(5, count)):
                            # Try 0x30 stride (compact) and 0x60 stride (full FTransform)
                            for stride in [0x30, 0x60]:
                                boff = bi * stride
                                if boff + 24 <= len(bone_data):
                                    # Translation should be at offset 0x20 in FTransform (after quaternion)
                                    # or at offset 0x10 in compact form
                                    for toff in [0x10, 0x20]:
                                        if boff + toff + 24 <= len(bone_data):
                                            x, y, z = struct.unpack_from('<3d', bone_data, boff + toff)
                                            if 10000 < abs(x) < 10000000 or 10000 < abs(y) < 10000000:
                                                print(f"    Bone[{bi}] stride={stride} toff={toff}: ({x:.1f}, {y:.1f}, {z:.1f})")
                    print()

    # Dump any pointer arrays that might be hitpoints (looking for TArray patterns)
    print("\n=== SCANNING FOR TARRAY PATTERNS ===\n")

    actor_data = mem.read_memory(wasp, 0x2000)
    if actor_data:
        for off in range(0, len(actor_data) - 16, 8):
            ptr = struct.unpack_from('<Q', actor_data, off)[0]
            next_val = struct.unpack_from('<Q', actor_data, off + 8)[0]

            # TArray pattern: valid pointer followed by count/capacity (small numbers)
            count = next_val & 0xFFFFFFFF
            capacity = (next_val >> 32) & 0xFFFFFFFF

            if is_valid_ptr(ptr) and 1 <= count <= 20 and count <= capacity <= 50:
                print(f"+0x{off:04x}: TArray? ptr=0x{ptr:x} count={count} cap={capacity}")

                # Dump array contents
                arr_data = mem.read_memory(ptr, count * 8)
                if arr_data:
                    valid_ptrs = 0
                    for i in range(count):
                        elem = struct.unpack_from('<Q', arr_data, i * 8)[0]
                        is_ptr = is_valid_ptr(elem)
                        if is_ptr:
                            valid_ptrs += 1
                        print(f"  [{i}] 0x{elem:016x} {'PTR' if is_ptr else ''}")

                    # If all elements are valid pointers, this might be component array
                    if valid_ptrs == count and count >= 3:
                        print(f"  ^ ALL VALID POINTERS - might be hitpoint components!")

                        # Dump first component
                        first = struct.unpack_from('<Q', arr_data, 0)[0]
                        print(f"\n  --- First element @ 0x{first:x} ---")
                        comp_data = mem.read_memory(first, 0x400)
                        if comp_data:
                            for coff in range(0, len(comp_data), 8):
                                cval = struct.unpack_from('<Q', comp_data, coff)[0]
                                cf64 = struct.unpack_from('<d', comp_data, coff)[0]

                                mark = ""
                                if is_valid_ptr(cval):
                                    mark = " <-- PTR"
                                if 50000 < abs(cf64) < 1000000:
                                    mark += f" [COORD d={cf64:.1f}]"

                                if mark:
                                    print(f"    +0x{coff:03x}: 0x{cval:016x}{mark}")
                print()

    # First get actor's main position from RootComponent
    print("\n=== GETTING ACTOR MAIN POSITION ===\n")
    actor_x, actor_y, actor_z = 0.0, 0.0, 0.0
    root_comp = struct.unpack('<Q', mem.read_memory(wasp + 0x228, 8))[0]
    if is_valid_ptr(root_comp):
        # ComponentToWorld translation is typically at 0x248 or 0x260
        for pos_off in [0x248, 0x260, 0x1D0]:
            rc_data = mem.read_memory(root_comp + pos_off, 24)
            if rc_data:
                x, y, z = struct.unpack('<3d', rc_data)
                if 10000 < abs(x) < 10000000 or 10000 < abs(y) < 10000000:
                    actor_x, actor_y, actor_z = x, y, z
                    print(f"Actor position (RootComp+0x{pos_off:x}): ({x:.1f}, {y:.1f}, {z:.1f})")
                    break

    if actor_x == 0 and actor_y == 0:
        print("Could not find actor position!")

    # Scan actor memory for ALL FVector triplets (potential inline hitpoint positions)
    print("\n=== SCANNING ACTOR FOR INLINE POSITIONS ===\n")
    actor_data = mem.read_memory(wasp, 0x2000)
    if actor_data:
        print("Looking for FVector triplets near actor or as relative offsets...")
        for off in range(0, len(actor_data) - 24, 8):
            x, y, z = struct.unpack_from('<3d', actor_data, off)

            # Check if world position near actor
            dx = abs(x - actor_x)
            dy = abs(y - actor_y)
            dz = abs(z - actor_z)

            if dx < 50000 and dy < 50000 and dz < 50000:
                if dx > 500 or dy > 500:  # Not the actor itself, but near it
                    print(f"+0x{off:04x}: WORLD ({x:.1f}, {y:.1f}, {z:.1f}) delta=({dx:.0f}, {dy:.0f}, {dz:.0f})")

            # Also check for small relative offsets (hitpoint corners within ~10m of center)
            if abs(x) < 10000 and abs(y) < 10000 and abs(z) < 10000:
                if abs(x) > 100 or abs(y) > 100:  # Non-trivial offset
                    print(f"+0x{off:04x}: RELATIVE? ({x:.1f}, {y:.1f}, {z:.1f})")

    # Now scan components for positions NEAR the actor
    print("\n=== DETAILED HITPOINT COMPONENT DUMP (0x09f8 TArray) ===\n")

    arr_ptr_data = mem.read_memory(wasp + 0x09f8, 16)
    if arr_ptr_data:
        arr_ptr = struct.unpack('<Q', arr_ptr_data[:8])[0]
        arr_info = struct.unpack('<Q', arr_ptr_data[8:16])[0]
        count = arr_info & 0xFFFFFFFF

        print(f"TArray @ actor+0x09f8: ptr=0x{arr_ptr:x} count={count}")

        if is_valid_ptr(arr_ptr) and count <= 10:
            ptr_data = mem.read_memory(arr_ptr, count * 8)
            if ptr_data:
                for i in range(count):
                    comp = struct.unpack_from('<Q', ptr_data, i * 8)[0]
                    print(f"\n--- Hitpoint Component [{i}] @ 0x{comp:x} ---")

                    if is_valid_ptr(comp):
                        # Dump entire component and look for coords near actor
                        comp_data = mem.read_memory(comp, 0x500)
                        if comp_data:
                            print(f"  Looking for coords near actor ({actor_x:.0f}, {actor_y:.0f}, {actor_z:.0f})...")

                            # Scan ALL offsets for world positions near actor
                            for off in range(0, len(comp_data) - 24, 8):
                                x, y, z = struct.unpack_from('<3d', comp_data, off)

                                # Check if this position is near actor (within 50000 units = 5m)
                                dx = abs(x - actor_x)
                                dy = abs(y - actor_y)
                                dz = abs(z - actor_z)

                                if dx < 50000 and dy < 50000 and dz < 50000:
                                    if dx > 100 or dy > 100 or dz > 100:  # Not identical
                                        print(f"  +0x{off:03x}: NEAR! ({x:.1f}, {y:.1f}, {z:.1f}) delta=({dx:.0f}, {dy:.0f}, {dz:.0f})")

                            # Also dump raw hex of first 0x100 bytes to see structure
                            print(f"\n  Raw hex dump (first 0x100):")
                            for off in range(0, min(0x100, len(comp_data)), 32):
                                hex_str = ' '.join(f'{b:02x}' for b in comp_data[off:off+32])
                                print(f"    +0x{off:03x}: {hex_str}")

    print("\n[+] Dump complete!")
    print(f"[*] Output saved - search for [COORD] markers for position data")

if __name__ == '__main__':
    main()
