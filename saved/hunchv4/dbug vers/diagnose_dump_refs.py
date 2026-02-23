#!/usr/bin/env python3
"""Affiche les valeurs lues pour les premières refs mov [rip+disp] du dump."""
import sys
import os
import struct

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from find_offsets_reverse import load_dump, find_mov_rip_refs, is_valid_ptr, find_exe_bases_in_dump

dump_path = sys.argv[1] if len(sys.argv) > 1 else "/home/valrianlibert/arc_raiders_coredump"
base = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x1850000

dump = load_dump(dump_path)
exe_bases = find_exe_bases_in_dump(dump)
if exe_bases and base not in exe_bases:
    base = exe_bases[0]
print(f"Base: 0x{base:x}")

refs = find_mov_rip_refs(dump, base, base, base + 0x600000)
print(f"Refs: {len(refs)}\n")

for i, (instr_addr, target_addr, offset_from_base) in enumerate(refs[:15]):
    ptr_value = dump.read_u64(target_addr)
    uworld_indir = dump.read_u64(ptr_value) if ptr_value and is_valid_ptr(ptr_value) else None
    uworld = uworld_indir or (ptr_value if is_valid_ptr(ptr_value) else None)
    print(f"--- Ref {i+1}: instr=0x{instr_addr:x} target=0x{target_addr:x} offset_from_base=0x{offset_from_base:x}")
    print(f"    ptr_value @ target = 0x{ptr_value:x}" if ptr_value else "    ptr_value = (null)")
    print(f"    uworld (1 indir) = 0x{uworld_indir:x}" if uworld_indir else "    uworld (1 indir) = (null)")
    if uworld:
        for lo in [0x130, 0x128, 0x138]:
            level = dump.read_u64(uworld + lo)
            print(f"    level (uworld+0x{lo:x}) = 0x{level:x}" if level else f"    level (uworld+0x{lo:x}) = (null)")
            if level and is_valid_ptr(level):
                for co in [0x148, 0x140, 0x150]:
                    cluster = dump.read_u64(level + co)
                    cnt = dump.read_u32(level + co + 8) if cluster else None
                    print(f"      cluster (level+0x{co:x}) = 0x{cluster:x} count={cnt}" if cluster else f"      cluster (level+0x{co:x}) = (null)")
                    if cnt is not None and 0 <= cnt <= 50000 and cluster and is_valid_ptr(cluster):
                        actors_ptr = dump.read_u64(cluster + 0x90)
                        print(f"        -> VALID CHAIN? actors_ptr=0x{actors_ptr:x}")
                break
    print()
