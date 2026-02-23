#!/usr/bin/env python3
"""
ARC Raiders Radar - Memory Server v8 (TCP Multi-Client)
With World-to-Screen projection via CachedViewInfo
"""
import struct
try:
    import orjson
    _json_dumps = lambda x: orjson.dumps(x, option=orjson.OPT_APPEND_NEWLINE)
    _json_is_bytes = True
except ImportError:
    import json
    _json_dumps = lambda x: (json.dumps(x, separators=(',', ':')) + '\n').encode()
    _json_is_bytes = True
import json
import time
import sys
import os
import socket
import threading
import argparse
import math

BASE = 0x140000000
# --- UWorld / GameInstance ---
# Unicorn decrypt ranges (for reference): GWorld 0x39CAB6D-0x39CACA7, GameInstance 0x3000506-0x300055F
UWORLD_PTR_BASE_OFF = 0xDD29EE8   # [ptr] -> UWorld (updated; Steam may differ)
GWORLD_DIRECT_OFF = None
GAME_INSTANCE_CHAIN_OFFS = None
# Steam/community GameInstance decrypt uses uworld+0x2F0, shuffle 0x72, ROL16(15), XOR 0x57FB9B9616B40176
GAME_INSTANCE_STEAM_DECRYPT = False  # True = use Steam variant (uworld+0x2F0, etc.)
CACHED_VIEW_INFO_OFF = 0x1C8      # UWorld->CachedViewInfoRenderedLastFrame

# Level / World (from Offsets/last_offsets)
PERSISTENT_LEVEL_OFF = 0x130       # World->PersistentLevel (Level*)
LEVEL_ACTOR_CLUSTER_OFF = 0x148    # Level->ActorCluster (LevelActorContainer*)
LEVEL_ACTOR_CONTAINER_ACTORS_OFF = 0x90  # LevelActorContainer->Actors TArray (Data at +0, Count at +8)
# Chain B: build actuel (Levels TArray -> Level[i] -> Actors TArray at level+0x108)
UWORLD_LEVELS_ARRAY_OFF = None     # UWorld+0x230 = Levels TArray (Data at +0, Count at +8); None = use Chain A
LEVEL_ACTORS_ARRAY_OFF = None      # Level+0x108 = Actors TArray (Data at +0, Count at +8)
OWNING_WORLD_OFF = 0x128           # Level->OwningWorld (reference)
RELATIVE_LOCATION_OFF = 0x290      # SceneComponent->RelativeLocation (3 doubles)

# Offsets from Offsets/last_offsets
ROOT_COMPONENT_OFF = 0x220         # Actor->RootComponent (SceneComponent*)
POS_OFF = 0x290                    # SceneComponent->RelativeLocation (3 doubles) for root position
CLASS_DEFAULT_OBJECT_OFF = 0x00B0  # Actor->ClassDefaultObject
FNAME_ID_OFF = 0x50                # Container type identifier
PLAYER_STATE_OFF = 0x3C0           # Pawn->PlayerState
PLAYER_NAME_LENGTH_OFF = 1080      # PlayerState + offset to name length (u32)
PLAYER_NAME_PRIVATE_OFF = 1088     # PlayerState + offset to name buffer ptr (u64)
# GameInstance->LocalPlayers (TArray) -> LocalPlayer->PlayerController -> ViewTarget / Controller->Pawn
LOCAL_PLAYERS_OFF = 0xF0           # GameInstance->LocalPlayers
PLAYER_CONTROLLER_OFF = 0x98        # LocalPlayer->PlayerController
VIEW_TARGET_OFF = 0xC40            # PlayerController->ViewTarget (TViewTarget; first field = Actor*)
CONTROLLER_PAWN_OFF = 0x3E0        # Controller->Pawn (alternative to ViewTarget for controlled pawn)
HEALTH_COMPONENT_OFF = 0xD30        # PioneerPlayerCharacter->HealthComponent
ARMOR_OFF = 0x150                   # HealthComponent->Armor (ArmorSlot)
MAX_HEALTH_OFF = 0x308              # HealthComponent->MaxHealth
CACHED_HEALTH_OFF = 0x668           # HealthComponent->CachedHealth

# Bone Offsets (from Offsets/last_offsets)
MESH_COMPONENT_OFF = 0x428          # Character->Mesh (SkeletalMeshComponent*)
EMBARK_MESH_OFF = 0x7e8             # EmbarkCharacterBase->EmbarkMesh - for ARCs/bots
COMPONENT_TO_WORLD_OFF = 0x370       # Mesh->ComponentToWorld (FTransform)
BONE_ENCRYPTED_OFF = 0x7B0           # Mesh->BoneArray (encrypted)
BONE_LOD_IDX_OFF = 0x7EC             # Mesh->LOD index for bone double-buffer
# Community FName: xor_key BASE+0xDA69930; gnames BASE+0xD862800; masks 0xAA691A0/0xAA69210. Property: offset_enc 0xCC, size 0x100, ffield_owner 0xC0, array_dim 0xFC, element_size 0x108. OffsetInternal_xor 0xF1E15D1B

# Bot/Constructable Part Offsets (NuConstru/ConstructablePawn)
BOT_SKELETAL_REPLICATION_OFF = 0x1298  # NuConstru->SkeletalReplicationService (ConstructablePartReplicationServiceComponent*)
# PartDataArray is inline at service+0x160 (296 bytes), Items TArray at +0x110 within that
BOT_PART_ITEMS_PTR_OFF = 0x270         # Service + 0x160 + 0x110 = Items TArray ptr
BOT_PART_ITEMS_COUNT_OFF = 0x278       # Service + 0x160 + 0x118 = Items TArray count
# Each Item is ABBLowCompressedWorldTransform (96 bytes = FTransform)
# Translation (position) is at +0x20 within FTransform (3 doubles)

# Bone indices from Arc Raiders SDK (updated - Neck2 removed, Head shifted)
BONE_ROOT = 0
BONE_PELVIS = 1
BONE_SPINE1 = 2
BONE_SPINE2 = 3
BONE_CHEST = 4
BONE_NECK = 5
BONE_HEAD = 6
BONE_CLAVICLE_L = 8
BONE_UPPERARM_L = 9
BONE_LOWERARM_L = 10
BONE_HAND_L = 11
BONE_CLAVICLE_R = 42
BONE_UPPERARM_R = 43
BONE_LOWERARM_R = 44
BONE_HAND_R = 45
BONE_THIGH_L = 65
BONE_CALF_L = 66
BONE_FOOT_L = 67
BONE_THIGH_R = 69
BONE_CALF_R = 70
BONE_FOOT_R = 71

# Bone hierarchy (parent indices)
BONE_PARENTS = {
    0: -1,    # Root
    1: 0,     # Pelvis -> Root
    2: 1,     # Spine1 -> Pelvis
    3: 2,     # Spine2 -> Spine1
    4: 3,     # Chest -> Spine2
    5: 4,     # Neck -> Chest
    6: 5,     # Head -> Neck
    8: 4,     # Clavicle_L -> Chest
    9: 8,     # UpperArm_L -> Clavicle_L
    10: 9,    # LowerArm_L -> UpperArm_L
    11: 10,   # Hand_L -> LowerArm_L
    42: 4,    # Clavicle_R -> Chest
    43: 42,   # UpperArm_R -> Clavicle_R
    44: 43,   # LowerArm_R -> UpperArm_R
    45: 44,   # Hand_R -> LowerArm_R
    65: 1,    # Thigh_L -> Pelvis
    66: 65,   # Calf_L -> Thigh_L
    67: 66,   # Foot_L -> Calf_L
    69: 1,    # Thigh_R -> Pelvis
    70: 69,   # Calf_R -> Thigh_R
    71: 70,   # Foot_R -> Calf_R
}

# Simplified bone connections for skeleton drawing
BONE_CONNECTIONS = [
    (1, 4), (4, 5), (5, 6),  # Pelvis -> Chest -> Neck -> Head
    (4, 8), (8, 9), (9, 10),  # Left shoulder/arm
    (4, 42), (42, 43), (43, 44),  # Right shoulder/arm
    (1, 65), (65, 66), (66, 67),  # Left leg/foot
    (1, 69), (69, 70), (70, 71),  # Right leg/foot
]

# Bones to output (simplified set for overlay/aim assist)
BONE_OUTPUT_INDICES = [1, 4, 5, 6, 8, 9, 10, 42, 43, 44, 65, 66, 67, 69, 70, 71]
# Bone indices to read (includes parents for correct transforms)
BONE_READ_INDICES = [0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 42, 43, 44, 65, 66, 67, 69, 70, 71]
# Fast path: Only bones 0-6 for aim assist (head=6, chest=4, pelvis=1 + parents)
AIM_BONE_INDICES = [0, 1, 2, 3, 4, 5, 6]
AIM_BONE_OUTPUT = [1, 4, 6]  # Pelvis, Chest, Head - what aim assist actually uses


# Dummy bone offsets relative to the actor origin (right, forward, up) in cm.
# Dummy bone offsets: (right, forward, up) in cm relative to center (pelvis level)
# Positive up = higher (head above pelvis)
# Scaled to 90% (10% smaller)
DUMMY_BONE_OFFSETS = {
    1:  (0,   0,    0),    # Pelvis (center reference)
    4:  (0,   0,   45),    # Chest
    5:  (0,   0,   63),    # Neck
    6:  (0,   0,   77),    # Head (top!)
    8:  (-14, 0,   50),    # Clavicle_L
    9:  (-27, 0,   45),    # UpperArm_L
    10: (-41, 0,   32),    # LowerArm_L
    42: (14,  0,   50),    # Clavicle_R
    43: (27,  0,   45),    # UpperArm_R
    44: (41,  0,   32),    # LowerArm_R
    65: (-11, 0,   -9),    # Thigh_L
    66: (-11, 0,  -41),    # Calf_L
    67: (-11, 0,  -72),    # Foot_L
    69: (11,  0,   -9),    # Thigh_R
    70: (11,  0,  -41),    # Calf_R
    71: (11,  0,  -72),    # Foot_R
}

MIN_BONES_FOR_SKELETON = 6

# Fast type checks (sets are O(1))
_STATIC_TYPES = frozenset(('loot', 'container', 'door'))
_BONE_TYPES = frozenset(('player', 'bot'))


# Feature toggles / budgets
ENABLE_PLAYER_NAMES = True
TARGET_FPS = 165
READ_FPS = 165
ACTOR_UPDATE_FPS = READ_FPS
BONES_FPS = TARGET_FPS  # Same as everything else
HEALTH_FPS = 20
MAX_ACTOR_CACHE = 5000
RSS_LOG = os.environ.get("MEMSERVER_RSS_LOG", "0") == "1"
RSS_LOG_INTERVAL = float(os.environ.get("MEMSERVER_RSS_INTERVAL", "5.0"))

# Test Dummies - für Aim-Assist Tests ohne echte Spieler
TEST_DUMMY_COUNT = 0            # Anzahl aktiver Dummies (0-4)
TEST_DUMMY_DISTANCE = 300       # Entfernung zum Spieler in cm (3m) - nur für initiale Platzierung
TEST_DUMMY_HEIGHT_OFFSET = 0    # Höhenoffset in cm
_dummy_positions = []           # Liste von (x, y, z) Positionen
_dummy_world_offset = None
_last_player_pos = None         # Letzte bekannte Spielerposition für Dummy-Spawn
CMD_SOCKET_PATH = '/tmp/mem_server_cmd.sock'
LOOT_POS_UPDATE_INTERVAL = 20.0
CONTAINER_POS_UPDATE_INTERVAL = 30.0
# Performance: limit static actors in output
MAX_LOOT_DIST = 5000      # 50m - don't send loot beyond this
MAX_LOOT_COUNT = 50       # Max loot items in output
MAX_CONTAINER_DIST = 10000  # 100m - don't send containers beyond this
MAX_CONTAINER_COUNT = 30  # Max containers in output
PLAYER_NAME_UPDATE_INTERVAL = 5.0
PLAYER_PTR_REFRESH_INTERVAL = 2.0
PREDICT_MAX_DT = 0.2
NO_CLIENT_SLEEP = 0.2
MEMSERVER_NICE = 5
MEMSERVER_CPU_AFFINITY = "auto"

# Screen dimensions
SCREEN_W = 1920
SCREEN_H = 1080

# EActorType - read from ClassDefaultObject offset
EACTOR_PLAYER = 0x010E0000     # Players
EACTOR_CHEST = 0x00080000      # Chests/containers
EACTOR_ARC_WASP = 0x000A0000   # AI enemies (Arc/Wasp bots)
EACTOR_LOOT = 0x000C0000       # Loose loot items
EACTOR_TARGET = 0x010A0000     # Player target (shooting range)

# VTable filtering removed - use type-ID only (like free script)
# Actor flag offset for filtering
ACTOR_FLAG_OFF = 0x1D0  # Actor + 0x1D0 -> flag (must be non-zero)

# Load overrides from offsets.json (same dir as script) when game updates
_offsets_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'offsets.json')
if os.path.exists(_offsets_path):
    try:
        with open(_offsets_path) as _f:
            _ov = json.load(_f)
        for _k, _v in _ov.items():
            if _k.startswith('_'):
                continue
            if _k not in globals():
                continue
            if _v is None:
                globals()[_k] = None
            elif isinstance(_v, list):
                globals()[_k] = _v
            elif isinstance(_v, bool):
                globals()[_k] = _v
            elif isinstance(_v, str):
                globals()[_k] = int(_v, 0)
            else:
                globals()[_k] = int(_v)
    except Exception as _e:
        print(f"[!] Failed to load {_offsets_path}: {_e}", file=sys.stderr)

# Limits
MAX_DIST = 15000
MIN_DIST = 10
MAX_ACTORS_PER_LEVEL = 2000
MAX_LEVELS = 50
ACTOR_BLOCK_SIZE = ROOT_COMPONENT_OFF + 8

# Actor cache
ACTOR_CACHE = {}
STALE_ACTOR_TIMEOUT = 8.0  # Must be > FULL_SCAN_INTERVAL
last_actor_update = 0.0
last_player_update = 0.0
last_player_ptr_refresh = 0.0
player_pawn = 0
player_root = 0
player_state = {
    'x': 0.0,
    'y': 0.0,
    'z': 0.0,
    'vx': 0.0,
    'vy': 0.0,
    'vz': 0.0,
    'last_pos_update': 0.0,
}

# Periodic full scan
last_full_scan = 0
FULL_SCAN_INTERVAL = 5.0  # Full scan every 5s (reduced frequency)
_last_zero_actors_log = 0.0  # throttle diagnostic when 0 actors

# Global state
mem_reader = None
game_pid = None
mem_mode = 'kernel'  # 'kernel' or 'proc'

_env_nice = os.environ.get('MEMSERVER_NICE')
if _env_nice:
    try:
        MEMSERVER_NICE = int(_env_nice)
    except ValueError:
        pass

_env_affinity = os.environ.get('MEMSERVER_CPU_AFFINITY')
if _env_affinity:
    MEMSERVER_CPU_AFFINITY = _env_affinity

def _env_int(name, default, min_value=1):
    val = os.environ.get(name)
    if not val:
        return default
    try:
        parsed = int(val)
    except ValueError:
        return default
    if parsed < min_value:
        return min_value
    return parsed

TARGET_FPS = _env_int("MEMSERVER_TARGET_FPS", TARGET_FPS)
READ_FPS = _env_int("MEMSERVER_READ_FPS", READ_FPS)
ACTOR_UPDATE_FPS = _env_int("MEMSERVER_ACTOR_UPDATE_FPS", ACTOR_UPDATE_FPS)
BONES_FPS = _env_int("MEMSERVER_BONES_FPS", BONES_FPS)
HEALTH_FPS = _env_int("MEMSERVER_HEALTH_FPS", HEALTH_FPS)
MAX_ACTOR_CACHE = _env_int("MEMSERVER_MAX_ACTOR_CACHE", MAX_ACTOR_CACHE, min_value=1000)
RSS_LOG = os.environ.get("MEMSERVER_RSS_LOG", "0") == "1"
try:
    RSS_LOG_INTERVAL = float(os.environ.get("MEMSERVER_RSS_INTERVAL", RSS_LOG_INTERVAL))
except ValueError:
    pass


# Performance tracking
read_count = 0
last_perf_time = 0
last_rss_log = 0

def get_rss_kb():
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        return int(parts[1])
    except Exception:
        return None
    return None


class ProcMemReader:
    """Read memory via /proc/{pid}/mem"""
    def __init__(self, pid):
        self.pid = pid
        self.mem_file = None
        self.mem_fd = None

    def open(self):
        try:
            self.mem_file = open(f'/proc/{self.pid}/mem', 'rb', buffering=0)
            self.mem_fd = self.mem_file.fileno()
            return True
        except:
            return False

    def read_memory(self, addr, size):
        if self.mem_fd is None:
            if not self.open():
                return None
        try:
            return os.pread(self.mem_fd, size, addr)
        except:
            return None

    def ping(self):
        return self.mem_fd is not None

    def set_target(self, pid):
        self.pid = pid
        return self.open()

def apply_scheduler_hints():
    if MEMSERVER_NICE:
        try:
            os.nice(MEMSERVER_NICE)
            print(f"[*] Set nice to +{MEMSERVER_NICE}", file=sys.stderr)
        except Exception as exc:
            print(f"[*] Nice set failed: {exc}", file=sys.stderr)

    affinity = MEMSERVER_CPU_AFFINITY
    if not affinity:
        return

    cpus = None
    if isinstance(affinity, str):
        aff = affinity.strip().lower()
        if aff == "auto":
            count = os.cpu_count() or 1
            if count >= 4:
                cpus = {count - 1, count - 2}
            else:
                cpus = {count - 1}
        else:
            parts = [p for p in aff.replace(';', ',').split(',') if p.strip()]
            try:
                cpus = {int(p) for p in parts}
            except ValueError:
                cpus = None
    elif isinstance(affinity, (list, tuple, set)):
        cpus = set(affinity)

    if cpus:
        try:
            os.sched_setaffinity(0, cpus)
            print(f"[*] Set CPU affinity to {sorted(cpus)}", file=sys.stderr)
        except Exception as exc:
            print(f"[*] CPU affinity set failed: {exc}", file=sys.stderr)


def read_u64(addr):
    global read_count
    read_count += 1
    d = mem_reader.read_memory(addr, 8)
    return struct.unpack('<Q', d)[0] if d and len(d) == 8 else 0

def read_u32(addr):
    global read_count
    read_count += 1
    d = mem_reader.read_memory(addr, 4)
    return struct.unpack('<I', d)[0] if d and len(d) == 4 else 0

def read_f32(addr):
    global read_count
    read_count += 1
    d = mem_reader.read_memory(addr, 4)
    return struct.unpack('<f', d)[0] if d and len(d) == 4 else 0.0

def read_f64(addr):
    global read_count
    read_count += 1
    d = mem_reader.read_memory(addr, 8)
    return struct.unpack('<d', d)[0] if d and len(d) == 8 else 0.0

def is_valid_ptr(p):
    return 0x10000 < p < 0x800000000000

def rol32(v, s):
    return ((v << s) | (v >> (32 - s))) & 0xFFFFFFFF

def rot32(val, l, r):
    """Rotate 32-bit parts within a 64-bit value"""
    parts = [((val >> (i * 32)) & 0xFFFFFFFF) for i in range(2)]
    parts = [((p << l) | (p >> r)) & 0xFFFFFFFF for p in parts]
    return parts[0] | (parts[1] << 32)

def ror32(v, s):
    """32-bit rotate right"""
    return ((v >> s) | (v << (32 - s))) & 0xFFFFFFFF

# FName decryption removed (not needed - using type-ID filtering like free script)

def decode_in_place(buf, max_len):
    if not buf or max_len <= 0:
        return

    v11 = 0
    for i in range(max_len):
        byte_val = buf[i] & 0xFF
        if byte_val == 0:
            break

        inner_term = (16777619 * v11 - 1584397723) & 0xFFFFFFFF
        rotated = rol32(inner_term, 15)
        v11 = (16777619 * (v11 + rotated)) & 0xFFFFFFFF

        xor_mask = v11 & 0x1F
        v13 = byte_val ^ xor_mask

        v14 = 0
        if ((v13 - 80) & 0xFFFFFFFF) < 0x2F:
            v14 = -47
        if ((v13 - 33) & 0xFFFFFFFF) < 0x2F:
            v14 = 47

        v15 = v13 + v14 - 48
        v16 = v13 + v14 - 53
        v17 = v13 + v14

        check_val = 1 if (v16 & 0xFFFFFFFF) >= 5 else 0
        v18 = (5 * check_val) - 5
        if (v15 & 0xFFFFFFFF) < 5:
            v18 = 5

        v19 = v17 + v18

        v20 = 0
        if ((v18 + v17 - 110) & 0xFFFFFFFF) < 0xD:
            v20 = -13
        if ((v17 + v18 - 97) & 0xFFFFFFFF) < 0xD:
            v20 = 13

        v21 = v19 + v20

        v22 = 0
        if ((v20 + v19 - 78) & 0xFFFFFFFF) < 0xD:
            v22 = -13
        if ((v19 + v20 - 65) & 0xFFFFFFFF) < 0xD:
            v22 = 13

        v23 = 0
        if ((v22 + v21 - 80) & 0xFFFFFFFF) < 0x2F:
            v23 = -47
        if ((v21 + v22 - 33) & 0xFFFFFFFF) < 0x2F:
            v23 = 47

        buf[i] = (v21 + v22 + v23) & 0xFF

def get_player_name(player_state):
    if not is_valid_ptr(player_state):
        return ""

    length = read_u32(player_state + PLAYER_NAME_LENGTH_OFF)
    buf_ptr = read_u64(player_state + PLAYER_NAME_PRIVATE_OFF)

    if not is_valid_ptr(buf_ptr) or length <= 0 or length > 512:
        return ""

    raw = mem_reader.read_memory(buf_ptr, length * 2)
    if not raw or len(raw) < length * 2:
        return ""

    wchars = list(struct.unpack('<' + 'H' * length, raw))
    wchars.append(0)

    if length >= 2:
        decode_in_place(wchars, length)

    out = []
    for c in wchars:
        if c == 0:
            break
        out.append(chr(c) if c <= 0x7F else '?')
    return ''.join(out)

def shuffle_epi8(data, mask):
    """_mm_shuffle_epi8 implementation"""
    out = bytearray(16)
    for i in range(16):
        m = mask[i]
        if m & 0x80:
            out[i] = 0
        else:
            out[i] = data[m & 0x0F]
    return bytes(out)

def _shufflelo_epi16(data_lo, imm8):
    """_mm_shufflelo_epi16: shuffle low 64 bits as 4x16-bit with imm8 indices."""
    words = [(data_lo >> (i * 16)) & 0xFFFF for i in range(4)]
    out = (
        words[(imm8 >> 0) & 3] |
        (words[(imm8 >> 2) & 3] << 16) |
        (words[(imm8 >> 4) & 3] << 32) |
        (words[(imm8 >> 6) & 3] << 48)
    )
    return out & 0xFFFFFFFFFFFFFFFF

def decrypt_game_instance(uworld):
    """Decrypt GameInstance: Steam variant (uworld+0x2F0, shuffle 0x72, ROL16 15, XOR) or original."""
    if GAME_INSTANCE_STEAM_DECRYPT:
        # Community Steam: read uworld+0x2F0, shufflelo 0x72, ROL16(15), XOR 0x57FB9B9616B40176
        tmp1 = mem_reader.read_memory(uworld + 0x2F0, 16)
        if not tmp1 or len(tmp1) < 16:
            return 0
        v2_lo = struct.unpack('<Q', tmp1[:8])[0]
        v2_lo = _shufflelo_epi16(v2_lo, 0x72)
        rotated = 0
        for i in range(4):
            val = (v2_lo >> (i * 16)) & 0xFFFF
            rot = ((val << 15) | (val >> 1)) & 0xFFFF
            rotated |= rot << (i * 16)
        v6 = rotated ^ 0x57FB9B9616B40176
        return uworld if v6 == 0 else v6

    # Original: uworld+0x2C0, shuffle_epi8 with BASE+0xAFBEF70, ROL16(5), XOR 0x9F737271C0F041C4
    tmp1 = mem_reader.read_memory(uworld + 0x2C0, 16)
    tmp2 = mem_reader.read_memory(BASE + 0xAFBEF70, 16)
    if not tmp1 or not tmp2 or len(tmp1) != 16 or len(tmp2) != 16:
        return 0
    v6 = shuffle_epi8(tmp1, tmp2)
    v6_lo = struct.unpack('<Q', v6[:8])[0]
    rotated = 0
    for i in range(4):
        val = (v6_lo >> (i * 16)) & 0xFFFF
        rot = ((val << 5) | (val >> 11)) & 0xFFFF
        rotated |= rot << (i * 16)
    if rotated == 0x9F737271C0F041C4:
        return uworld
    return rotated ^ 0x9F737271C0F041C4


def decrypt_bone_array(mesh):
    """Decrypt bone array pointer: shufflelo + ROL64 + shufflelo (from crypto.as)"""
    enc_data = mem_reader.read_memory(mesh + BONE_ENCRYPTED_OFF, 16)
    if not enc_data or len(enc_data) < 16:
        return 0, 0
    enc_lo, enc_hi = struct.unpack('<QQ', enc_data)

    # Step 1: _mm_shufflelo_epi16(data, 0x8D)
    # 0x8D = 0b10001101 -> indices: 1, 3, 0, 2
    words = [
        (enc_lo >> 0) & 0xFFFF,
        (enc_lo >> 16) & 0xFFFF,
        (enc_lo >> 32) & 0xFFFF,
        (enc_lo >> 48) & 0xFFFF,
    ]
    imm = 0x8D
    shuf1_lo = (words[(imm >> 0) & 3] |
                (words[(imm >> 2) & 3] << 16) |
                (words[(imm >> 4) & 3] << 32) |
                (words[(imm >> 6) & 3] << 48))
    shuf1_hi = enc_hi  # High qword unchanged in shufflelo

    # Step 2: ROL64 by 46
    rot_lo = ((shuf1_lo << 46) | (shuf1_lo >> 18)) & 0xFFFFFFFFFFFFFFFF
    rot_hi = ((shuf1_hi << 46) | (shuf1_hi >> 18)) & 0xFFFFFFFFFFFFFFFF

    # Step 3: _mm_shufflelo_epi16(result, 0x4B)
    # 0x4B = 0b01001011 -> indices: 3, 2, 2, 1
    words = [
        (rot_lo >> 0) & 0xFFFF,
        (rot_lo >> 16) & 0xFFFF,
        (rot_lo >> 32) & 0xFFFF,
        (rot_lo >> 48) & 0xFFFF,
    ]
    imm = 0x4B
    shuf2_lo = (words[(imm >> 0) & 3] |
                (words[(imm >> 2) & 3] << 16) |
                (words[(imm >> 4) & 3] << 32) |
                (words[(imm >> 6) & 3] << 48))

    base_ptr = shuf2_lo

    # LOD index at mesh + 0x7EC, final offset 0xC0
    lod_data = mem_reader.read_memory(mesh + BONE_LOD_IDX_OFF, 4)
    lod_idx = struct.unpack('<i', lod_data)[0] if lod_data and len(lod_data) == 4 else 0
    tarray_addr = base_ptr + (16 * lod_idx) + 0xC0
    bone_array = read_u64(tarray_addr)

    # Double-buffer fallback
    if bone_array == 0:
        other_idx = 1 if lod_idx == 0 else 0
        other_tarray = base_ptr + (16 * other_idx) + 0xC0
        bone_array = read_u64(other_tarray)
        tarray_addr = other_tarray

    # Bone count from TArray.Num (4 bytes after pointer)
    bone_count = read_u32(tarray_addr + 8) if bone_array else 0

    return bone_array, bone_count

def get_uworld():
    """Get UWorld: direct GWorld if set, else current pointer chain."""
    if GWORLD_DIRECT_OFF is not None:
        uworld = read_u64(BASE + GWORLD_DIRECT_OFF)
        return uworld if is_valid_ptr(uworld) else 0
    uworld_ptr_base = read_u64(BASE + UWORLD_PTR_BASE_OFF)
    if not is_valid_ptr(uworld_ptr_base):
        return 0
    return read_u64(uworld_ptr_base)


def get_game_instance(uworld):
    """Get GameInstance: optional direct chain (e.g. PhysX) without decrypt, else decrypt from UWorld."""
    if GAME_INSTANCE_CHAIN_OFFS is not None:
        addr = BASE
        for off in GAME_INSTANCE_CHAIN_OFFS:
            addr = read_u64(addr + off)
            if not is_valid_ptr(addr):
                return 0
        return addr
    return decrypt_game_instance(uworld)

def get_view_projection_matrix(uworld):
    """Get ViewProjectionMatrix from CachedViewInfoRenderedLastFrame (like free script)"""
    # Pointer at UWorld + 0x1C8
    arr_ptr = read_u64(uworld + CACHED_VIEW_INFO_OFF)
    if not is_valid_ptr(arr_ptr):
        return None

    # VP matrix at offset 0x00 (4x4 doubles, row-major, stride 0x20)
    data = mem_reader.read_memory(arr_ptr, 128)
    if not data or len(data) != 128:
        return None

    # 4x4 double matrix, row-major
    return struct.unpack('<16d', data)

def world_to_screen(world_pos, vp_matrix):
    """Project world position to screen coordinates"""
    if not vp_matrix:
        return None

    x, y, z = world_pos

    # Transform: clip = matrix * world_pos (with w=1)
    # matrix is column-major: col0, col1, col2, col3
    m = vp_matrix
    clip_x = m[0]*x + m[4]*y + m[8]*z + m[12]
    clip_y = m[1]*x + m[5]*y + m[9]*z + m[13]
    clip_z = m[2]*x + m[6]*y + m[10]*z + m[14]
    clip_w = m[3]*x + m[7]*y + m[11]*z + m[15]

    # Behind camera check
    if clip_w <= 0.0:
        return None

    # Perspective divide
    rhw = 1.0 / clip_w
    ndc_x = clip_x * rhw
    ndc_y = clip_y * rhw

    # NDC to screen
    screen_x = (ndc_x + 1.0) * 0.5 * SCREEN_W
    screen_y = (1.0 - ndc_y) * 0.5 * SCREEN_H

    return (screen_x, screen_y)

def quat_rotate_vector(q, v):
    """Rotate vector v by quaternion q (x,y,z,w)"""
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2 * (y * vz - z * vy)
    ty = 2 * (z * vx - x * vz)
    tz = 2 * (x * vy - y * vx)
    return (
        vx + w * tx + y * tz - z * ty,
        vy + w * ty + z * tx - x * tz,
        vz + w * tz + x * ty - y * tx
    )

def quat_multiply(q1, q2):
    """Multiply quaternions q1 * q2"""
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    return (
        w1*x2 + x1*w2 + y1*z2 - z1*y2,
        w1*y2 - x1*z2 + y1*w2 + z1*x2,
        w1*z2 + x1*y2 - y1*x2 + z1*w2,
        w1*w2 - x1*x2 - y1*y2 - z1*z2
    )

def transform_multiply(t1_rot, t1_trans, t2_rot, t2_trans):
    """Multiply two transforms: result = t1 * t2"""
    rotated_trans = quat_rotate_vector(t1_rot, t2_trans)
    result_trans = (
        t1_trans[0] + rotated_trans[0],
        t1_trans[1] + rotated_trans[1],
        t1_trans[2] + rotated_trans[2]
    )
    result_rot = quat_multiply(t1_rot, t2_rot)
    return result_rot, result_trans

def normalize_vec(v):
    """Normalize a 3D vector."""
    mag = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if mag == 0:
        return v
    return (v[0] / mag, v[1] / mag, v[2] / mag)

def get_player_axes():
    """Return normalized forward, right, up vectors from player root component."""
    if not is_valid_ptr(player_root) or not mem_reader:
        return None
    c2w_data = mem_reader.read_memory(player_root + COMPONENT_TO_WORLD_OFF, 64)
    if not c2w_data or len(c2w_data) < 64:
        return None
    rot = struct.unpack_from('<4d', c2w_data, 0)
    forward = normalize_vec(quat_rotate_vector(rot, (1, 0, 0)))
    right = normalize_vec(quat_rotate_vector(rot, (0, 1, 0)))
    up = normalize_vec(quat_rotate_vector(rot, (0, 0, 1)))
    return forward, right, up

def build_dummy_bones(center, right, forward, up, vp_matrix):
    """Generate dummy bone screen positions using the cached view projection matrix."""
    if not vp_matrix:
        return {}
    bones = {}
    for idx, offset in DUMMY_BONE_OFFSETS.items():
        dr, df, du = offset
        wx = center[0] + right[0] * dr + forward[0] * df + up[0] * du
        wy = center[1] + right[1] * dr + forward[1] * df + up[1] * du
        wz = center[2] + right[2] * dr + forward[2] * df + up[2] * du
        screen = world_to_screen((wx, wy, wz), vp_matrix)
        if screen:
            bones[str(idx)] = {
                'sx': screen[0],
                'sy': screen[1],
                'wx': wx,
                'wy': wy,
                'wz': wz,
            }
    return bones

_bone_debug_counter = 0

def get_actor_bones(actor, vp_matrix, cached_entry=None):
    """Get bone screen positions for an actor"""
    global _bone_debug_counter

    # Use cached mesh offset if available
    mesh = 0
    cached_mesh_off = cached_entry.get('mesh_off') if cached_entry else None

    if cached_mesh_off is not None:
        # Fast path: use cached offset
        mesh = read_u64(actor + cached_mesh_off)
        if not (is_valid_ptr(mesh) and mesh > 0x200000000):
            mesh = 0
            # Invalidate cache if mesh moved
            if cached_entry:
                cached_entry.pop('mesh_off', None)

    if not mesh:
        # Slow path: probe offsets (only on first access or cache miss)
        # 0x430 = Character.Mesh (SDK); bots may use EmbarkMesh 0x7e8
        mesh_offsets = [MESH_COMPONENT_OFF, EMBARK_MESH_OFF, 0x438, 0x440, 0x448]
        for off in mesh_offsets:
            candidate = read_u64(actor + off)
            if is_valid_ptr(candidate) and candidate > 0x200000000:
                test_data = mem_reader.read_memory(candidate + COMPONENT_TO_WORLD_OFF, 8)
                if test_data and len(test_data) == 8:
                    mesh = candidate
                    # Cache the working offset
                    if cached_entry is not None:
                        cached_entry['mesh_off'] = off
                    break

    if not is_valid_ptr(mesh) or mesh < 0x200000000:
        return None

    # Read ComponentToWorld transform (64 bytes: 4 doubles rot + 3 doubles trans + padding)
    c2w_data = mem_reader.read_memory(mesh + COMPONENT_TO_WORLD_OFF, 64)
    if not c2w_data or len(c2w_data) < 64:
        return None

    c2w_rot = struct.unpack_from('<4d', c2w_data, 0)
    c2w_trans = struct.unpack_from('<3d', c2w_data, 32)

    # Decrypt bone array (encrypted at mesh + 0x7B0)
    bone_ptr, bone_count = decrypt_bone_array(mesh)

    # Bots may have fewer bones than players - lowered from 72 to 8
    actor_type = cached_entry.get('type', '?') if cached_entry else '?'
    mesh_off = cached_entry.get('mesh_off', 0) if cached_entry else 0

    if not is_valid_ptr(bone_ptr) or bone_count < 8 or bone_count > 300:
        _bone_debug_counter += 1
        # More frequent debug for bots
        if (actor_type == 'bot' and _bone_debug_counter % 50 == 1) or _bone_debug_counter % 200 == 1:
            print(f"[BONE DEBUG] type={actor_type} mesh_off=0x{mesh_off:x} bone_ptr={hex(bone_ptr) if bone_ptr else 'None'} bone_count={bone_count} -> SKIP", file=sys.stderr)
        return None

    # Read bone transforms - read all available bones up to what we need
    # Player skeletons have ~72+ bones (need index 71), bot skeletons may differ
    needed_bones = max(BONE_READ_INDICES) + 1  # 72
    max_bone = min(bone_count, needed_bones)  # Read all available up to what we need

    # Debug output for bone reading
    _bone_debug_counter += 1
    # More frequent debug for bots
    if (actor_type == 'bot' and _bone_debug_counter % 100 == 1) or _bone_debug_counter % 500 == 1:
        print(f"[BONE DEBUG] type={actor_type} mesh_off=0x{mesh_off:x} bone_count={bone_count} reading {max_bone} bones", file=sys.stderr)

    bone_data = mem_reader.read_memory(bone_ptr, max_bone * 96)
    if not bone_data or len(bone_data) < max_bone * 96:
        return None

    # Parse bone transforms for the indices we care about (only if available)
    bones = {}
    for idx in BONE_READ_INDICES:
        if idx >= max_bone:
            continue  # Skip bones beyond what we read (bot skeletons)
        base = idx * 96
        rot = struct.unpack_from('<4d', bone_data, base)
        trans = struct.unpack_from('<3d', bone_data, base + 32)
        bones[idx] = {'rot': rot, 'trans': trans}

    # Calculate component-space transforms using hierarchy
    comp_space = {}

    def get_comp_space(idx):
        if idx in comp_space:
            return comp_space[idx]
        if idx not in bones:
            return ((0,0,0,1), (0,0,0))

        bone = bones[idx]
        parent_idx = BONE_PARENTS.get(idx, -1)

        if parent_idx < 0 or parent_idx not in bones:
            comp_space[idx] = (bone['rot'], bone['trans'])
        else:
            parent_rot, parent_trans = get_comp_space(parent_idx)
            result_rot, result_trans = transform_multiply(
                parent_rot, parent_trans,
                bone['rot'], bone['trans']
            )
            comp_space[idx] = (result_rot, result_trans)
        return comp_space[idx]

    # Get world positions and project to screen
    bone_screens = {}
    for idx in BONE_OUTPUT_INDICES:
        comp_rot, comp_trans = get_comp_space(idx)

        # Transform to world space
        world_trans = quat_rotate_vector(c2w_rot, comp_trans)
        world_pos = (
            world_trans[0] + c2w_trans[0],
            world_trans[1] + c2w_trans[1],
            world_trans[2] + c2w_trans[2]
        )

        # Project to screen
        screen = world_to_screen(world_pos, vp_matrix)
        if screen:
            # Use string keys for JSON compatibility with overlay
            bone_screens[str(idx)] = {
                'sx': screen[0],
                'sy': screen[1],
                'wx': world_pos[0],
                'wy': world_pos[1],
                'wz': world_pos[2],
            }

    # Debug: show how many bones found for bots
    if _bone_debug_counter % 500 == 2 and cached_entry:
        actor_type = cached_entry.get('type', '?')
        if actor_type == 'bot':
            print(f"[BONE DEBUG] bot bones found: {len(bone_screens)} parsed_bones={len(bones)} indices={list(bones.keys())}", file=sys.stderr)

    return bone_screens


def get_aim_bones(actor, vp_matrix, cached_entry=None):
    """Fast path: Only read bones 0-6 for aim assist (head=6, chest=4, pelvis=1)"""
    # Use cached mesh offset if available
    mesh = 0
    cached_mesh_off = cached_entry.get('mesh_off') if cached_entry else None

    if cached_mesh_off is not None:
        mesh = read_u64(actor + cached_mesh_off)
        if not (is_valid_ptr(mesh) and mesh > 0x200000000):
            mesh = 0
            if cached_entry:
                cached_entry.pop('mesh_off', None)

    if not mesh:
        mesh_offsets = [MESH_COMPONENT_OFF, EMBARK_MESH_OFF, 0x438, 0x440, 0x448]
        for off in mesh_offsets:
            candidate = read_u64(actor + off)
            if is_valid_ptr(candidate) and candidate > 0x200000000:
                test_data = mem_reader.read_memory(candidate + COMPONENT_TO_WORLD_OFF, 8)
                if test_data and len(test_data) == 8:
                    mesh = candidate
                    if cached_entry is not None:
                        cached_entry['mesh_off'] = off
                    break

    if not is_valid_ptr(mesh) or mesh < 0x200000000:
        return None

    # Read ComponentToWorld transform
    c2w_data = mem_reader.read_memory(mesh + COMPONENT_TO_WORLD_OFF, 64)
    if not c2w_data or len(c2w_data) < 64:
        return None

    c2w_rot = struct.unpack_from('<4d', c2w_data, 0)
    c2w_trans = struct.unpack_from('<3d', c2w_data, 32)

    # Decrypt bone array (encrypted)
    bone_ptr, bone_count = decrypt_bone_array(mesh)

    if not is_valid_ptr(bone_ptr) or bone_count < 7 or bone_count > 200:
        return None

    # FAST PATH: Only read first 7 bones (672 bytes) for indices 0-6
    bone_data = mem_reader.read_memory(bone_ptr, 7 * 96)  # 672 bytes
    if not bone_data or len(bone_data) < 7 * 96:
        return None

    # Parse bone transforms for indices 0-6
    bones = {}
    for idx in AIM_BONE_INDICES:
        base = idx * 96
        rot = struct.unpack_from('<4d', bone_data, base)
        trans = struct.unpack_from('<3d', bone_data, base + 32)
        bones[idx] = {'rot': rot, 'trans': trans}

    # Calculate component-space transforms using hierarchy
    comp_space = {}

    def get_comp_space(idx):
        if idx in comp_space:
            return comp_space[idx]
        if idx not in bones:
            return ((0,0,0,1), (0,0,0))

        bone = bones[idx]
        parent_idx = BONE_PARENTS.get(idx, -1)

        if parent_idx < 0 or parent_idx not in bones:
            comp_space[idx] = (bone['rot'], bone['trans'])
        else:
            parent_rot, parent_trans = get_comp_space(parent_idx)
            result_rot, result_trans = transform_multiply(
                parent_rot, parent_trans,
                bone['rot'], bone['trans']
            )
            comp_space[idx] = (result_rot, result_trans)
        return comp_space[idx]

    # Get world positions and project to screen (only aim bones)
    bone_screens = {}
    for idx in AIM_BONE_OUTPUT:
        comp_rot, comp_trans = get_comp_space(idx)

        world_trans = quat_rotate_vector(c2w_rot, comp_trans)
        world_pos = (
            world_trans[0] + c2w_trans[0],
            world_trans[1] + c2w_trans[1],
            world_trans[2] + c2w_trans[2]
        )

        screen = world_to_screen(world_pos, vp_matrix)
        if screen:
            bone_screens[str(idx)] = {
                'sx': screen[0],
                'sy': screen[1],
                'wx': world_pos[0],
                'wy': world_pos[1],
                'wz': world_pos[2],
            }

    return bone_screens


# Colors for bot parts visualization (different color per part index)
BOT_PART_COLORS = [
    '#FF0000',  # 0: Red
    '#00FF00',  # 1: Green
    '#0000FF',  # 2: Blue
    '#FFFF00',  # 3: Yellow
    '#FF00FF',  # 4: Magenta
    '#00FFFF',  # 5: Cyan
    '#FF8000',  # 6: Orange
    '#8000FF',  # 7: Purple
    '#00FF80',  # 8: Spring Green
    '#FF0080',  # 9: Rose
    '#80FF00',  # 10: Lime
    '#0080FF',  # 11: Sky Blue
]


def get_bot_parts(actor, vp_matrix, cached_entry=None):
    """Read bot part positions from SkeletalReplicationService.

    Path: Bot+0x1298 -> SkeletalReplicationService
          Service+0x270 -> Items TArray ptr (PartDataArray+0x110)
          Service+0x278 -> Items count
          Each Item: 96 bytes FTransform, Translation at +0x20 (3 doubles)
    """
    global read_count

    # Read SkeletalReplicationService pointer
    skel_service = read_u64(actor + BOT_SKELETAL_REPLICATION_OFF)
    if not is_valid_ptr(skel_service):
        return None

    # Read Items TArray (ptr and count)
    items_ptr = read_u64(skel_service + BOT_PART_ITEMS_PTR_OFF)
    items_count = read_u32(skel_service + BOT_PART_ITEMS_COUNT_OFF)

    if not is_valid_ptr(items_ptr) or items_count == 0 or items_count > 50:
        return None

    # Read all items at once (each is 96 bytes FTransform)
    all_data = mem_reader.read_memory(items_ptr, items_count * 96)
    if not all_data or len(all_data) < items_count * 96:
        return None

    parts = {}
    for i in range(items_count):
        # Translation is at +0x20 within each 96-byte FTransform
        offset = i * 96 + 0x20
        try:
            x, y, z = struct.unpack_from('<3d', all_data, offset)

            # Sanity check - positions should be reasonable
            if abs(x) > 1e9 or abs(y) > 1e9 or abs(z) > 1e9:
                continue

            screen = world_to_screen((x, y, z), vp_matrix)
            if screen:
                color = BOT_PART_COLORS[i % len(BOT_PART_COLORS)]
                parts[str(i)] = {
                    'sx': screen[0],
                    'sy': screen[1],
                    'wx': x,
                    'wy': y,
                    'wz': z,
                    'color': color,
                }
        except struct.error:
            continue

    return parts if parts else None


def get_actor_health(actor):
    """Get actor health (current/max/armor/max_armor) from HealthComponent.
    Optimized: 2 reads instead of 6 (batch read + parse locally)

    ArmorSlot layout (at HealthComponent + 0x150):
      0x0: Health (current armor)
      0x8: HealthPerPlate (max armor)
    """
    global read_count
    health_comp = read_u64(actor + HEALTH_COMPONENT_OFF)
    if not is_valid_ptr(health_comp):
        return None

    # Batch read: ARMOR_OFF (0x150) to CACHED_HEALTH_OFF+8 (0x670)
    # Total: 0x520 = 1312 bytes - one syscall instead of 6
    read_count += 1
    data = mem_reader.read_memory(health_comp + ARMOR_OFF, 0x520)
    if not data or len(data) < 0x520:
        return None

    # Parse from buffer (offsets relative to ARMOR_OFF = 0x150)
    # ArmorSlot.Health @ 0x150 -> offset 0 (current armor)
    # ArmorSlot.HealthPerPlate @ 0x158 -> offset 0x8 (max armor)
    # MaxHealth @ 0x308 -> offset 0x1B8
    # CachedHealth @ 0x668 -> offset 0x518

    armor = struct.unpack_from('<d', data, 0)[0]
    if not (0.0 <= armor < 10000.0):
        armor = struct.unpack_from('<f', data, 0)[0]

    max_armor = struct.unpack_from('<d', data, 0x8)[0]
    if not (0.0 <= max_armor < 10000.0):
        max_armor = struct.unpack_from('<f', data, 0x8)[0]

    max_health = struct.unpack_from('<d', data, 0x1B8)[0]
    if not (0.0 < max_health < 10000.0):
        max_health = struct.unpack_from('<f', data, 0x1B8)[0]

    current = struct.unpack_from('<d', data, 0x518)[0]
    if not (0.0 <= current < 10000.0):
        current = struct.unpack_from('<f', data, 0x518)[0]

    if not (math.isfinite(max_health) and math.isfinite(current) and math.isfinite(armor)):
        return None

    if 0.0 < max_health < 10000.0:
        return (current, max_health, armor, max_armor)
    return None

def get_exe_base_from_maps(pid):
    """Return the load base of the main exe from /proc/pid/maps. Handles ASLR (Proton/Wine/native)."""
    exe_name = None
    try:
        exe_link = os.readlink(f'/proc/{pid}/exe')
        exe_name = os.path.basename(exe_link).lower()
    except Exception:
        pass
    best_start, best_size = None, 0
    fallback_start, fallback_size = None, 0
    first_exe_with_path = None
    first_exe_any = None
    try:
        with open(f'/proc/{pid}/maps') as f:
            for line in f:
                parts = line.split()
                if len(parts) < 2:
                    continue
                addrs = parts[0].split('-')
                start, end = int(addrs[0], 16), int(addrs[1], 16)
                perms = parts[1]
                if 'x' not in perms:
                    continue
                path = parts[5] if len(parts) > 5 else ''
                if first_exe_any is None:
                    first_exe_any = start
                if not path or path.startswith('['):
                    continue
                size = end - start
                if first_exe_with_path is None:
                    first_exe_with_path = start
                if exe_name and exe_name in path.lower():
                    if size > best_size:
                        best_size = size
                        best_start = start
                if 'pioneergame' in path.lower() or 'arc raiders' in path.lower() or path.endswith('.exe'):
                    if size > fallback_size:
                        fallback_size = size
                        fallback_start = start
    except Exception:
        pass
    return best_start or fallback_start or first_exe_with_path or first_exe_any

def find_game_pid():
    """Find game PID: PioneerGame/Arc Raiders in cmdline, then highest RSS (same as offset_validator)."""
    best_pid, best_rss = None, 0
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            with open(f'/proc/{pid}/cmdline') as f:
                cmd = f.read().replace('\x00', ' ').strip()
            if 'PioneerGame' not in cmd and 'Arc Raiders' not in cmd:
                continue
            with open(f'/proc/{pid}/status') as f:
                rss = 0
                for line in f:
                    if line.startswith('VmRSS:'):
                        rss = int(line.split()[1])
                        break
            if rss > best_rss:
                best_rss, best_pid = rss, int(pid)
        except Exception:
            continue
    return best_pid

def update_cached_actor(addr, x, y, z, actor_type, meta=None):
    """Update or add actor to cache"""
    now = time.time()
    entry = ACTOR_CACHE.get(addr, {})
    prev_t = entry.get('last_pos_update', now)
    prev_x = entry.get('x', x)
    prev_y = entry.get('y', y)
    prev_z = entry.get('z', z)
    dt = now - prev_t
    if dt > 0:
        entry['vx'] = (x - prev_x) / dt
        entry['vy'] = (y - prev_y) / dt
        entry['vz'] = (z - prev_z) / dt
    entry.update({
        'x': x, 'y': y, 'z': z,
        'type': actor_type,
        'last_seen': now,
        'last_pos_update': now,
        'last_full_seen': now,
    })
    if meta:
        entry.update(meta)
    ACTOR_CACHE[addr] = entry

def predict_position(entry, now):
    dt = now - entry.get('last_pos_update', now)
    if dt <= 0:
        return entry['x'], entry['y'], entry['z']
    if dt > PREDICT_MAX_DT:
        dt = PREDICT_MAX_DT
    vx = entry.get('vx', 0.0)
    vy = entry.get('vy', 0.0)
    vz = entry.get('vz', 0.0)
    return (
        entry['x'] + vx * dt,
        entry['y'] + vy * dt,
        entry['z'] + vz * dt,
    )

def get_data():
    global ACTOR_CACHE, read_count, last_perf_time
    global last_full_scan, last_actor_update
    global last_player_update, last_player_ptr_refresh, player_pawn, player_root, player_state
    global last_rss_log, _last_zero_actors_log

    try:
        now = time.time()
        bone_interval = 1.0 / BONES_FPS if BONES_FPS > 0 else 0.0
        health_interval = 1.0 / HEALTH_FPS if HEALTH_FPS > 0 else 0.0

        # Performance logging
        if now - last_perf_time >= 1.0:
            print(f"[PERF] Reads/sec: {read_count}, Cached: {len(ACTOR_CACHE)}", file=sys.stderr)
            read_count = 0
            last_perf_time = now
        if RSS_LOG and (now - last_rss_log) >= RSS_LOG_INTERVAL:
            rss_kb = get_rss_kb()
            if rss_kb is not None:
                print(f"[MEM] RSS: {rss_kb} KB | Cached: {len(ACTOR_CACHE)}", file=sys.stderr)
            last_rss_log = now

        do_full_scan = (now - last_full_scan) >= FULL_SCAN_INTERVAL
        do_quick_update = (now - last_actor_update) >= (1.0 / ACTOR_UPDATE_FPS)
        if do_quick_update:
            last_actor_update = now

        # Get UWorld via pointer chain (fast)
        uworld = get_uworld()
        if not is_valid_ptr(uworld):
            return {'error': 'UWorld invalid'}

        # Get view projection matrix for W2S
        vp_matrix = get_view_projection_matrix(uworld)

        do_player_update = (now - last_player_update) >= (1.0 / READ_FPS)
        if do_player_update or not is_valid_ptr(player_root):
            if (now - last_player_ptr_refresh) >= PLAYER_PTR_REFRESH_INTERVAL or not is_valid_ptr(player_root):
                gi = get_game_instance(uworld)
                if not is_valid_ptr(gi):
                    return {'error': 'GameInstance decrypt failed'}
                lp_array = read_u64(gi + LOCAL_PLAYERS_OFF)
                lp = read_u64(lp_array)
                pc = read_u64(lp + PLAYER_CONTROLLER_OFF)
                player_pawn = read_u64(pc + VIEW_TARGET_OFF)
                player_root = read_u64(player_pawn + ROOT_COMPONENT_OFF)
                last_player_ptr_refresh = now
            if not is_valid_ptr(player_root):
                return {'error': 'Player root component invalid'}

            pos_data = mem_reader.read_memory(player_root + POS_OFF, 24)
            if not pos_data or len(pos_data) < 24:
                return {'error': 'Player position read failed'}

            my_x, my_y, my_z = struct.unpack_from('<ddd', pos_data, 0)
            prev_t = last_player_update or now
            dt = now - prev_t
            if dt > 0:
                player_state['vx'] = (my_x - player_state['x']) / dt
                player_state['vy'] = (my_y - player_state['y']) / dt
                player_state['vz'] = (my_z - player_state['z']) / dt
            player_state['x'] = my_x
            player_state['y'] = my_y
            player_state['z'] = my_z
            player_state['last_pos_update'] = now
            last_player_update = now

        my_x, my_y, my_z = predict_position(player_state, now)
        my_pawn = player_pawn  # Save for self-exclusion

        # Update global player pos for dummy spawning
        global _last_player_pos
        _last_player_pos = (my_x, my_y, my_z)

        actors = []
        loot_found = 0
        found_addrs = set()

        # Periodic full scan
        if do_full_scan:
            last_full_scan = now

            # Build list of (actors_ptr, batch_count) from either chain
            actor_sources = []
            if UWORLD_LEVELS_ARRAY_OFF is not None and LEVEL_ACTORS_ARRAY_OFF is not None:
                # Chain B: UWorld.Levels[] -> Level[i] -> Actors TArray at level+LEVEL_ACTORS_ARRAY_OFF
                levels_ptr = read_u64(uworld + UWORLD_LEVELS_ARRAY_OFF)
                levels_count = read_u32(uworld + UWORLD_LEVELS_ARRAY_OFF + 8)
                if is_valid_ptr(levels_ptr) and 0 < levels_count <= MAX_LEVELS:
                    for level_idx in range(min(levels_count, MAX_LEVELS)):
                        level = read_u64(levels_ptr + level_idx * 8)
                        if not is_valid_ptr(level):
                            continue
                        aptr = read_u64(level + LEVEL_ACTORS_ARRAY_OFF)
                        acnt = read_u32(level + LEVEL_ACTORS_ARRAY_OFF + 8)
                        if is_valid_ptr(aptr) and 0 < acnt <= 5000:
                            actor_sources.append((aptr, min(acnt, MAX_ACTORS_PER_LEVEL)))
            else:
                # Chain A: PersistentLevel -> ActorCluster -> Actors TArray
                level = read_u64(uworld + PERSISTENT_LEVEL_OFF)
                cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF) if is_valid_ptr(level) else 0
                actors_ptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF) if is_valid_ptr(cluster) else 0
                actors_count = read_u32(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF + 8) if is_valid_ptr(cluster) else 0
                if is_valid_ptr(actors_ptr) and 0 < actors_count <= 5000:
                    actor_sources.append((actors_ptr, min(actors_count, MAX_ACTORS_PER_LEVEL)))

            for actors_ptr, batch_count in actor_sources:
                actor_data = mem_reader.read_memory(actors_ptr, batch_count * 8)
                if actor_data and len(actor_data) == batch_count * 8:
                    for i in range(batch_count):
                        actor = struct.unpack_from('<Q', actor_data, i * 8)[0]
                        if not is_valid_ptr(actor) or (is_valid_ptr(my_pawn) and actor == my_pawn):
                            continue

                        # Read actor block (cdo/root + flags)
                        read_count += 1
                        header = mem_reader.read_memory(actor, ACTOR_BLOCK_SIZE)
                        if not header or len(header) < ACTOR_BLOCK_SIZE:
                            continue

                        # Type-ID filtering (like free script, no VTable checks)
                        cdo = struct.unpack_from('<I', header, CLASS_DEFAULT_OBJECT_OFF)[0]
                        actor_type_id = cdo & 0xFFFF0000

                        if actor_type_id not in (EACTOR_PLAYER, EACTOR_ARC_WASP, EACTOR_CHEST, EACTOR_LOOT, EACTOR_TARGET):
                            continue

                        # Flag check (must be non-zero, like free script)
                        flag = struct.unpack_from('<Q', header, ACTOR_FLAG_OFF)[0] if len(header) > ACTOR_FLAG_OFF + 8 else 0
                        if flag == 0:
                            continue

                        # Determine type from CDO
                        if actor_type_id == EACTOR_PLAYER:
                            actor_type = 'player'
                        elif actor_type_id == EACTOR_ARC_WASP:
                            actor_type = 'bot'
                        elif actor_type_id == EACTOR_CHEST:
                            actor_type = 'container'
                        elif actor_type_id == EACTOR_LOOT:
                            actor_type = 'loot'
                        elif actor_type_id == EACTOR_TARGET:
                            actor_type = 'bot'
                        else:
                            continue

                        if actor_type in _STATIC_TYPES:
                            cached = ACTOR_CACHE.get(actor)
                            if cached:
                                interval = LOOT_POS_UPDATE_INTERVAL if actor_type == 'loot' else CONTAINER_POS_UPDATE_INTERVAL
                                if (now - cached.get('last_pos_update', 0.0)) < interval:
                                    cached['last_seen'] = now
                                    found_addrs.add(actor)
                                    continue

                        # Read position
                        rc = struct.unpack_from('<Q', header, ROOT_COMPONENT_OFF)[0]
                        if not is_valid_ptr(rc):
                            continue

                        read_count += 1
                        pos_data = mem_reader.read_memory(rc + POS_OFF, 24)
                        if not pos_data or len(pos_data) < 24:
                            continue

                        x, y, z = struct.unpack_from('<ddd', pos_data, 0)
                        if abs(x) > 1e8 or abs(y) > 1e8 or abs(x) < 100:
                            continue

                        # Distance check
                        dist = ((x - my_x)**2 + (y - my_y)**2)**0.5
                        if dist > MAX_DIST or dist < MIN_DIST:
                            continue

                        meta = {'root': rc}

                        if ENABLE_PLAYER_NAMES and actor_type == 'player':
                            cached = ACTOR_CACHE.get(actor)
                            ps = cached.get('player_state', 0) if cached else 0
                            if not is_valid_ptr(ps):
                                ps = read_u64(actor + PLAYER_STATE_OFF)
                                if is_valid_ptr(ps):
                                    meta['player_state'] = ps
                            if is_valid_ptr(ps):
                                last_name = cached.get('player_name_last', 0.0) if cached else 0.0
                                if not cached or not cached.get('player_name') or (now - last_name) >= PLAYER_NAME_UPDATE_INTERVAL:
                                    pname = get_player_name(ps)
                                    if pname:
                                        meta['player_name'] = pname
                                        meta['player_name_last'] = now

                        update_cached_actor(actor, x, y, z, actor_type, meta=meta)
                        found_addrs.add(actor)

        if do_quick_update:
            # Quick-update existing cached actors
            stale_actors = []
            max_dist_sq = MAX_DIST * MAX_DIST
            for addr in list(ACTOR_CACHE.keys()):
                # Skip newly added actors
                if addr in found_addrs:
                    continue

                entry = ACTOR_CACHE.get(addr)
                if not entry:
                    continue
                if entry.get('type') in _STATIC_TYPES:
                    continue

                rc = entry.get('root', 0)
                if not is_valid_ptr(rc):
                    rc = read_u64(addr + ROOT_COMPONENT_OFF)
                    if not is_valid_ptr(rc):
                        stale_actors.append(addr)
                        continue
                    entry['root'] = rc

                read_count += 1
                pos_data = mem_reader.read_memory(rc + POS_OFF, 24)
                if not pos_data or len(pos_data) < 24:
                    stale_actors.append(addr)
                    continue

                x, y, z = struct.unpack_from('<ddd', pos_data, 0)

                dist_sq = (x - my_x) ** 2 + (y - my_y) ** 2
                if dist_sq > max_dist_sq:
                    stale_actors.append(addr)
                    continue

                prev_t = entry.get('last_pos_update', now)
                prev_x = entry.get('x', x)
                prev_y = entry.get('y', y)
                prev_z = entry.get('z', z)
                dt = now - prev_t
                if dt > 0:
                    entry['vx'] = (x - prev_x) / dt
                    entry['vy'] = (y - prev_y) / dt
                    entry['vz'] = (z - prev_z) / dt
                entry['x'] = x
                entry['y'] = y
                entry['z'] = z
                entry['last_seen'] = now
                entry['last_pos_update'] = now

            # Remove stale actors
            for addr in stale_actors:
                del ACTOR_CACHE[addr]

        # Build output - single pass with inline stale removal
        bots_found = 0
        actor_items = []
        stale_by_time = []
        full_scan_timeout = max(FULL_SCAN_INTERVAL * 3.0, STALE_ACTOR_TIMEOUT)
        static_stale_timeout = 60.0  # Static actors (containers) bleiben länger
        min_dist_sq = MIN_DIST * MIN_DIST
        for addr, data in ACTOR_CACHE.items():
            actor_type = data.get('type')
            last_seen = data.get('last_seen', now)

            # Static types (containers/loot/doors) haben längeren Timeout
            if actor_type in _STATIC_TYPES:
                if (now - last_seen) > static_stale_timeout:
                    stale_by_time.append(addr)
                    continue
            else:
                # Dynamic actors (players/bots) normaler Timeout
                if (now - last_seen) > STALE_ACTOR_TIMEOUT:
                    stale_by_time.append(addr)
                    continue
                if (now - data.get('last_full_seen', now)) > full_scan_timeout:
                    stale_by_time.append(addr)
                    continue
            # Inline predict_position to avoid function call overhead
            dt = now - data.get('last_pos_update', now)
            if dt > PREDICT_MAX_DT:
                dt = PREDICT_MAX_DT
            px = data['x'] + data.get('vx', 0.0) * dt
            py = data['y'] + data.get('vy', 0.0) * dt
            pz = data['z'] + data.get('vz', 0.0) * dt
            dx, dy = px - my_x, py - my_y
            dist_sq = dx * dx + dy * dy
            if dist_sq < min_dist_sq:
                continue
            dist = dist_sq ** 0.5

            # Filter static actors by distance
            atype = data.get('type')
            if atype == 'loot' and dist > MAX_LOOT_DIST:
                continue
            if atype == 'container' and dist > MAX_CONTAINER_DIST:
                continue

            actor_items.append((addr, data, dist, (px, py, pz)))
        for addr in stale_by_time:
            ACTOR_CACHE.pop(addr, None)

        # Hard cap cache size to avoid growth in long sessions
        if len(ACTOR_CACHE) > MAX_ACTOR_CACHE:
            sorted_addrs = sorted(
                ACTOR_CACHE.items(),
                key=lambda item: item[1].get('last_seen', 0.0)
            )
            to_drop = len(ACTOR_CACHE) - MAX_ACTOR_CACHE
            for addr, _ in sorted_addrs[:to_drop]:
                ACTOR_CACHE.pop(addr, None)

        # Separate and limit static actors for performance
        dynamic_items = []
        loot_items = []
        container_items = []
        for item in actor_items:
            atype = item[1].get('type')
            if atype == 'loot':
                loot_items.append(item)
            elif atype == 'container':
                container_items.append(item)
            else:
                dynamic_items.append(item)

        # Sort by distance and limit counts
        loot_items.sort(key=lambda x: x[2])  # x[2] is dist
        container_items.sort(key=lambda x: x[2])
        loot_items = loot_items[:MAX_LOOT_COUNT]
        container_items = container_items[:MAX_CONTAINER_COUNT]

        # Combine: dynamic first (players/bots), then limited static
        actor_items = dynamic_items + loot_items + container_items

        for addr, data, dist, (px, py, pz) in actor_items:
            if data['type'] == 'bot':
                bots_found += 1
            elif data['type'] == 'container':
                loot_found += 1
            elif data['type'] == 'loot':
                loot_found += 1

            # World-to-screen projection
            screen_pos = world_to_screen((px, py, pz), vp_matrix)

            actor_data = {
                'addr': hex(addr),
                'x': px, 'y': py, 'z': pz,
                'dist': dist,
                'type': data['type']
            }

            if screen_pos:
                actor_data['sx'] = screen_pos[0]
                actor_data['sy'] = screen_pos[1]

            if data['type'] == 'player':
                if ENABLE_PLAYER_NAMES and data.get('player_name'):
                    actor_data['player_name'] = data['player_name']

            # Bones only for players - bots don't have SkeletalMesh bones
            if data['type'] == 'player' and dist < 20000:  # < 200m
                # TIER 1: Aim bones - always update (fast path, 768 bytes)
                aim_bones = get_aim_bones(addr, vp_matrix, cached_entry=data)
                if aim_bones:
                    data['aim_bones'] = aim_bones

                # TIER 2: Full skeleton - update at BONES_FPS
                if bone_interval > 0.0:
                    last_bone = data.get('last_bone_update', 0.0)
                    if (now - last_bone) >= bone_interval:
                        full_bones = get_actor_bones(addr, vp_matrix, cached_entry=data)
                        if full_bones:
                            data['bones'] = full_bones
                            if len(full_bones) >= MIN_BONES_FOR_SKELETON:
                                data['bone_connections'] = BONE_CONNECTIONS
                            else:
                                data.pop('bone_connections', None)
                        data['last_bone_update'] = now

                # Merge aim bones into output (aim bones override skeleton bones)
                output_bones = dict(data.get('bones') or {})
                if data.get('aim_bones'):
                    output_bones.update(data['aim_bones'])

                if output_bones:
                    actor_data['bones'] = output_bones
                    if data.get('bone_connections'):
                        actor_data['bone_connections'] = data['bone_connections']

            # Bot parts (from SkeletalReplicationService) - each part in different color
            if data['type'] == 'bot' and dist < 30000:  # < 300m
                if bone_interval > 0.0:
                    last_parts = data.get('last_parts_update', 0.0)
                    if (now - last_parts) >= bone_interval:
                        bot_parts = get_bot_parts(addr, vp_matrix, cached_entry=data)
                        if bot_parts:
                            data['bot_parts'] = bot_parts
                        data['last_parts_update'] = now

                if data.get('bot_parts'):
                    actor_data['bot_parts'] = data['bot_parts']

            # Health for players and bots
            if data['type'] in ('player', 'bot'):
                if health_interval > 0.0:
                    last_health = data.get('last_health_update', 0.0)
                    if (now - last_health) >= health_interval:
                        health_info = get_actor_health(addr)
                        if health_info:
                            current, max_health, armor, max_armor = health_info
                            data['health'] = max(0.0, current)
                            data['max_health'] = max(1.0, max_health)  # Prevent div by zero
                            data['armor'] = max(0.0, armor)
                            data['max_armor'] = max(1.0, max_armor) if max_armor > 0 else 100.0
                        data['last_health_update'] = now

                if 'health' in data:
                    actor_data['health'] = data['health']
                if 'max_health' in data:
                    actor_data['max_health'] = data['max_health']
                if 'armor' in data:
                    actor_data['armor'] = data['armor']
                if 'max_armor' in data:
                    actor_data['max_armor'] = data['max_armor']

            actors.append(actor_data)

        # Test Dummies einfügen (mehrere möglich)
        if TEST_DUMMY_COUNT > 0:
            global _dummy_positions

            # Axes für Bone-Rendering (aktuelle Kamera-Orientierung)
            axes = get_player_axes()
            if axes:
                forward, right, up = axes
            else:
                forward, right, up = ((1, 0, 0), (0, 1, 0), (0, 0, 1))

            for i, dummy_pos in enumerate(_dummy_positions[:TEST_DUMMY_COUNT]):
                dummy_x, dummy_y, dummy_z = dummy_pos

                screen_pos = world_to_screen((dummy_x, dummy_y, dummy_z), vp_matrix)
                dummy_bones = build_dummy_bones((dummy_x, dummy_y, dummy_z), right, forward, up, vp_matrix)
                dx = dummy_x - my_x
                dy = dummy_y - my_y
                dz = dummy_z - my_z
                dummy_dist = math.sqrt(dx * dx + dy * dy + dz * dz)

                dummy_actor = {
                    "addr": f"0xDEADBEEF{i}",
                    "type": "player",
                    "name": f"DUMMY_{i+1}",
                    "dist": dummy_dist,
                    "x": dummy_x, "y": dummy_y, "z": dummy_z,
                }
                if screen_pos:
                    dummy_actor["sx"] = screen_pos[0]
                    dummy_actor["sy"] = screen_pos[1]
                if dummy_bones:
                    dummy_actor["bones"] = dummy_bones
                    if len(dummy_bones) >= MIN_BONES_FOR_SKELETON:
                        dummy_actor["bone_connections"] = BONE_CONNECTIONS

                actors.append(dummy_actor)

        # Diagnostic quand 0 acteurs (throttle 5s)
        if len(actors) == 0 and (now - _last_zero_actors_log) >= 5.0:
            _last_zero_actors_log = now
            if UWORLD_LEVELS_ARRAY_OFF is not None and LEVEL_ACTORS_ARRAY_OFF is not None:
                lv_ptr = read_u64(uworld + UWORLD_LEVELS_ARRAY_OFF) if is_valid_ptr(uworld) else 0
                lv_count = read_u32(uworld + UWORLD_LEVELS_ARRAY_OFF + 8) if is_valid_ptr(uworld) else 0
                l0 = read_u64(lv_ptr) if is_valid_ptr(lv_ptr) else 0
                aptr = read_u64(l0 + LEVEL_ACTORS_ARRAY_OFF) if is_valid_ptr(l0) else 0
                acount = read_u32(l0 + LEVEL_ACTORS_ARRAY_OFF + 8) if is_valid_ptr(l0) else 0
                print(
                    f"[0 ACTEURS] Chain B: BASE=0x{BASE:X} uworld=0x{uworld:X if uworld else 0} levels=0x{lv_ptr:X} n={lv_count} "
                    f"level[0]=0x{l0:X} actors_ptr=0x{aptr:X} count={acount} | Verifie offsets.json",
                    file=sys.stderr,
                )
            else:
                level = read_u64(uworld + PERSISTENT_LEVEL_OFF) if is_valid_ptr(uworld) else 0
                cluster = read_u64(level + LEVEL_ACTOR_CLUSTER_OFF) if is_valid_ptr(level) else 0
                aptr = read_u64(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF) if is_valid_ptr(cluster) else 0
                acount = read_u32(cluster + LEVEL_ACTOR_CONTAINER_ACTORS_OFF + 8) if is_valid_ptr(cluster) else 0
                print(
                    f"[0 ACTEURS] Chain A: BASE=0x{BASE:X} uworld=0x{uworld:X if uworld else 0} level=0x{level:X} cluster=0x{cluster:X} "
                    f"actors_ptr=0x{aptr:X} count={acount} | Verifie offsets.json",
                    file=sys.stderr,
                )
        return {
            'player': {'x': my_x, 'y': my_y, 'z': my_z},
            'actors': actors,
            'stats': {
                'total': len(ACTOR_CACHE),
                'bots': bots_found,
                'loot': loot_found
            }
        }
    except Exception as e:
        return {'error': str(e)}

def get_current_player_pos():
    """Get current player position for dummy spawning"""
    return _last_player_pos

def command_listener_thread():
    """Listen for commands via Unix socket"""
    global TEST_DUMMY_COUNT, _dummy_positions

    # Remove old socket
    try:
        if os.path.exists(CMD_SOCKET_PATH):
            os.remove(CMD_SOCKET_PATH)
    except (PermissionError, OSError):
        pass  # Ignore if can't remove

    cmd_sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    cmd_sock.bind(CMD_SOCKET_PATH)
    os.chmod(CMD_SOCKET_PATH, 0o666)
    cmd_sock.setblocking(False)

    print(f"[*] Command socket listening on {CMD_SOCKET_PATH}", file=sys.stderr)

    while True:
        try:
            data = cmd_sock.recv(1024).decode().strip()
            if data == 'spawn_dummy':
                # Spawn a new dummy in front of the player
                pos = get_current_player_pos()
                if pos:
                    # Get player forward direction and spawn dummy in front
                    axes = get_player_axes()
                    if axes:
                        forward, right, up = axes
                    else:
                        forward = (1, 0, 0)  # Default forward
                    # Spawn 300cm (3m) in front of player
                    spawn_dist = TEST_DUMMY_DISTANCE
                    dummy_pos = (
                        pos[0] + forward[0] * spawn_dist,
                        pos[1] + forward[1] * spawn_dist,
                        pos[2] + TEST_DUMMY_HEIGHT_OFFSET
                    )
                    _dummy_positions.append(dummy_pos)
                    TEST_DUMMY_COUNT = len(_dummy_positions)
                    print(f"[DUMMY] Spawned #{TEST_DUMMY_COUNT} at {dummy_pos} (dist={spawn_dist}cm)", file=sys.stderr)
                else:
                    print("[DUMMY] Failed - no player position", file=sys.stderr)
            elif data == 'despawn_dummy':
                # Remove last dummy
                if _dummy_positions:
                    _dummy_positions.pop()
                    TEST_DUMMY_COUNT = len(_dummy_positions)
                    print(f"[DUMMY] Despawned, {TEST_DUMMY_COUNT} remaining", file=sys.stderr)
                else:
                    print("[DUMMY] No dummies to despawn", file=sys.stderr)
            elif data == 'despawn_all':
                _dummy_positions.clear()
                TEST_DUMMY_COUNT = 0
                print("[DUMMY] All despawned", file=sys.stderr)
        except BlockingIOError:
            time.sleep(0.1)
        except Exception as e:
            print(f"[CMD] Error: {e}", file=sys.stderr)
            time.sleep(0.1)

def reproject_w2s(actors, vp_matrix):
    """Re-project all world positions to screen at full framerate"""
    if not vp_matrix:
        return
    for actor in actors:
        # Actor position
        wx, wy, wz = actor.get('x'), actor.get('y'), actor.get('z')
        if wx is not None:
            screen = world_to_screen((wx, wy, wz), vp_matrix)
            if screen:
                actor['sx'] = screen[0]
                actor['sy'] = screen[1]
            else:
                actor.pop('sx', None)
                actor.pop('sy', None)

        # Bone positions
        bones = actor.get('bones')
        if bones:
            for bone_id, bone in bones.items():
                bwx = bone.get('wx')
                if bwx is not None:
                    bscreen = world_to_screen((bwx, bone['wy'], bone['wz']), vp_matrix)
                    if bscreen:
                        bone['sx'] = bscreen[0]
                        bone['sy'] = bscreen[1]


# Shared state for decoupled W2S
_last_frame_data = None
_frame_data_lock = threading.Lock()


def data_collector_thread():
    """Background thread that collects game data at lower rate"""
    global _last_frame_data

    collect_interval = 1.0 / READ_FPS if READ_FPS > 0 else 0.01
    while True:
        frame_start = time.time()
        data = get_data()

        with _frame_data_lock:
            _last_frame_data = data

        elapsed = time.time() - frame_start
        sleep_for = collect_interval - elapsed
        if sleep_for > 0:
            time.sleep(sleep_for)


def broadcast_thread(clients, clients_lock, shm_writer=None):
    """High-frequency broadcast with fresh W2S projection every frame"""
    global mem_reader, game_pid

    target_interval = 1.0 / TARGET_FPS if TARGET_FPS > 0 else 0.0
    while True:
        # Always run if we have shm_writer OR clients
        with clients_lock:
            has_clients = bool(clients)
        if not has_clients and not shm_writer:
            time.sleep(NO_CLIENT_SLEEP)
            continue

        frame_start = time.time()

        # Get latest collected data (shallow copy to avoid race)
        with _frame_data_lock:
            if _last_frame_data is None:
                time.sleep(0.001)
                continue
            # Copy actors list to avoid mutation during iteration
            data = {
                'player': _last_frame_data.get('player'),
                'actors': list(_last_frame_data.get('actors', [])),
                'stats': _last_frame_data.get('stats'),
            }

        if data['actors']:
            # Fresh VP matrix read every frame for smooth W2S
            uworld = get_uworld()
            if is_valid_ptr(uworld):
                vp_matrix = get_view_projection_matrix(uworld)
                # Re-project all positions with fresh matrix
                reproject_w2s(data['actors'], vp_matrix)

        # Write to shared memory (ultra-low latency path)
        if shm_writer and data and 'actors' in data and 'player' in data:
            player = data['player']
            shm_writer.write_frame(data['actors'], (player['x'], player['y'], player['z']))

        # Also send via TCP for compatibility
        if has_clients and data:
            json_data = _json_dumps(data)

            with clients_lock:
                dead_clients = []
                for client in clients:
                    try:
                        client.sendall(json_data)
                    except:
                        dead_clients.append(client)

                # Remove dead clients
                for client in dead_clients:
                    try:
                        client.close()
                    except:
                        pass
                    clients.remove(client)
                    print(f"[*] Client disconnected. Total: {len(clients)}", file=sys.stderr)

        if target_interval > 0.0:
            elapsed = time.time() - frame_start
            sleep_for = target_interval - elapsed
            if sleep_for > 0:
                time.sleep(sleep_for)

def main():
    global mem_reader, game_pid, mem_mode, BASE

    parser = argparse.ArgumentParser(description='ARC Raiders Memory Server')
    parser.add_argument('--mode', choices=['kernel', 'proc', 'genl', 'arcmem'], default='arcmem',
                        help='Memory reading method: arcmem (arc_mem.ko), kernel (spectre.ko), proc (/proc/mem), or genl (process_mem_base)')
    parser.add_argument('--shm', action='store_true',
                        help='Enable shared memory output')
    args = parser.parse_args()

    mem_mode = args.mode
    use_shm = args.shm

    print(f"[*] ARC Raiders Radar Server v8 (Mode: {mem_mode})", file=sys.stderr)
    apply_scheduler_hints()

    # Find game
    print(f"[*] Finding game...", file=sys.stderr)
    game_pid = find_game_pid()
    if not game_pid:
        print(f"[-] Game not found! Make sure it's running.", file=sys.stderr)
        sys.exit(1)
    print(f"[+] Found game PID: {game_pid}", file=sys.stderr)

    # Use exe base from /proc/pid/maps (ASLR: chaque lancement a une BASE différente)
    base_from_maps = get_exe_base_from_maps(game_pid)
    if base_from_maps is not None:
        BASE = base_from_maps
        print(f"[+] Using exe base from maps: 0x{BASE:x}", file=sys.stderr)
    else:
        print(f"[*] Using BASE from offsets.json: 0x{BASE:x}", file=sys.stderr)

    # Initialize memory reader
    if mem_mode == 'kernel':
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from kernel_client import KernelClient

        print(f"[*] Connecting to kernel module (spectre.ko)...", file=sys.stderr)
        mem_reader = KernelClient()
        if not mem_reader.ping():
            print(f"[-] Kernel module not responding!", file=sys.stderr)
            sys.exit(1)
        mem_reader.set_target(game_pid)
        print(f"[+] Kernel module connected", file=sys.stderr)
    elif mem_mode == 'genl':
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from genl_client import GenlClient

        print(f"[*] Connecting to process_mem_base module...", file=sys.stderr)
        mem_reader = GenlClient()
        if not mem_reader.ping():
            print(f"[-] process_mem_base module not responding!", file=sys.stderr)
            sys.exit(1)
        mem_reader.set_target(game_pid)
        print(f"[+] process_mem_base connected", file=sys.stderr)
    elif mem_mode == 'arcmem':
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from arc_mem_client import ArcMemClient

        print(f"[*] Connecting to arc_mem module...", file=sys.stderr)
        mem_reader = ArcMemClient()
        if not mem_reader.ping():
            print(f"[-] arc_mem module not responding! Load with: sudo insmod arc_mem.ko", file=sys.stderr)
            sys.exit(1)
        mem_reader.set_target(game_pid)
        print(f"[+] arc_mem module connected", file=sys.stderr)
    else:
        print(f"[*] Opening /proc/{game_pid}/mem...", file=sys.stderr)
        mem_reader = ProcMemReader(game_pid)
        if not mem_reader.open():
            print(f"[-] Failed to open /proc/mem! Run as root or use kernel mode.", file=sys.stderr)
            sys.exit(1)
        print(f"[+] /proc/mem opened", file=sys.stderr)

    # Optional shared memory writer (disabled by default)
    shm_writer = None
    if use_shm:
        try:
            from shm_protocol import ShmWriter
        except Exception as e:
            print(f"[-] Failed to import shm_protocol ({e}), using TCP only", file=sys.stderr)
            use_shm = False
        else:
            shm_writer = ShmWriter()
            if shm_writer.open():
                print(f"[+] Shared memory initialized at /dev/shm/arc_esp", file=sys.stderr)
            else:
                print(f"[-] Failed to initialize shared memory, using TCP only", file=sys.stderr)
                shm_writer = None
                use_shm = False
    if not use_shm:
        print(f"[*] Shared memory disabled; using TCP only", file=sys.stderr)

    # TCP Server setup (kept for compatibility)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # Disable Nagle for low latency
    server.bind(('127.0.0.1', 5555))
    server.listen(5)
    print(f"[+] TCP Server listening on 127.0.0.1:5555", file=sys.stderr)

    clients = []
    clients_lock = threading.Lock()

    # Start data collector thread (slower, does memory reads)
    collector = threading.Thread(target=data_collector_thread, daemon=True)
    collector.start()

    # Start broadcast thread with shared memory (fast, only W2S)
    broadcaster = threading.Thread(target=broadcast_thread, args=(clients, clients_lock, shm_writer), daemon=True)
    broadcaster.start()

    # Start command listener thread
    cmd_listener = threading.Thread(target=command_listener_thread, daemon=True)
    cmd_listener.start()

    print(f"[*] Waiting for clients...", file=sys.stderr)

    # Accept clients loop
    while True:
        try:
            client, addr = server.accept()
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # Low latency
            with clients_lock:
                clients.append(client)
            print(f"[+] Client connected from {addr}. Total: {len(clients)}", file=sys.stderr)
        except KeyboardInterrupt:
            break

    server.close()

if __name__ == '__main__':
    main()
