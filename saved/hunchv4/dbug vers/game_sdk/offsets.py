"""
Arc Raiders game offsets and constants.
Loaded from offsets.json when present; otherwise defaults (from mem_server / community).
"""
import os
import json

# Default offsets (hex) - match mem_server / offsets.json
DEFAULTS = {
    "BASE": 0x140000000,
    "UWORLD_PTR_BASE_OFF": 0xDD29EE8,
    "CACHED_VIEW_INFO_OFF": 0x1C8,
    "PERSISTENT_LEVEL_OFF": 0x130,
    "LEVEL_ACTOR_CLUSTER_OFF": 0x148,
    "LEVEL_ACTOR_CONTAINER_ACTORS_OFF": 0x90,
    "ROOT_COMPONENT_OFF": 0x220,
    "POS_OFF": 0x290,
    "CLASS_DEFAULT_OBJECT_OFF": 0xB0,
    "FNAME_ID_OFF": 0x50,
    "PLAYER_STATE_OFF": 0x3C0,
    "PLAYER_NAME_LENGTH_OFF": 1080,
    "PLAYER_NAME_PRIVATE_OFF": 1088,
    "LOCAL_PLAYERS_OFF": 0xF0,
    "PLAYER_CONTROLLER_OFF": 0x98,
    "VIEW_TARGET_OFF": 0xC40,
    "HEALTH_COMPONENT_OFF": 0xD30,
    "ARMOR_OFF": 0x150,
    "MAX_HEALTH_OFF": 0x308,
    "CACHED_HEALTH_OFF": 0x668,
    "MESH_COMPONENT_OFF": 0x428,
    "EMBARK_MESH_OFF": 0x7E8,
    "COMPONENT_TO_WORLD_OFF": 0x370,
    "BONE_ENCRYPTED_OFF": 0x7B0,
    "BONE_LOD_IDX_OFF": 0x7EC,
    "BOT_SKELETAL_REPLICATION_OFF": 0x1298,
    "BOT_PART_ITEMS_PTR_OFF": 0x270,
    "BOT_PART_ITEMS_COUNT_OFF": 0x278,
    "ACTOR_FLAG_OFF": 0x1D0,
}

# Actor type IDs (ClassDefaultObject / FName) - from mem_server
EACTOR_PLAYER = 0x010E0000
EACTOR_CHEST = 0x00080000
EACTOR_ARC_WASP = 0x000A0000
EACTOR_LOOT = 0x000C0000
EACTOR_TARGET = 0x010A0000

# Bone indices (from mem_server)
BONE_ROOT, BONE_PELVIS, BONE_SPINE1, BONE_SPINE2, BONE_CHEST = 0, 1, 2, 3, 4
BONE_NECK, BONE_HEAD = 5, 6
BONE_CLAVICLE_L, BONE_UPPERARM_L, BONE_LOWERARM_L, BONE_HAND_L = 8, 9, 10, 11
BONE_CLAVICLE_R, BONE_UPPERARM_R, BONE_LOWERARM_R, BONE_HAND_R = 42, 43, 44, 45
BONE_THIGH_L, BONE_CALF_L, BONE_FOOT_L = 65, 66, 67
BONE_THIGH_R, BONE_CALF_R, BONE_FOOT_R = 69, 70, 71

BONE_PARENTS = {
    0: -1, 1: 0, 2: 1, 3: 2, 4: 3, 5: 4, 6: 5,
    8: 4, 9: 8, 10: 9, 11: 10,
    42: 4, 43: 42, 44: 43, 45: 44,
    65: 1, 66: 65, 67: 66,
    69: 1, 70: 69, 71: 70,
}

# Typical bones to read for ESP/aim
BONE_READ_INDICES = [0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 42, 43, 44, 65, 66, 67, 69, 70, 71]
BONE_OUTPUT_INDICES = [1, 4, 5, 6, 8, 9, 10, 42, 43, 44, 65, 66, 67, 69, 70, 71]


def load_offsets(path=None):
    """Load offsets from JSON file. Returns dict of name -> int (no _comment keys)."""
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "offsets.json")
    if not os.path.exists(path):
        return dict(DEFAULTS)
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        return dict(DEFAULTS)
    out = dict(DEFAULTS)
    for k, v in data.items():
        if k.startswith("_"):
            continue
        if k not in DEFAULTS:
            continue
        if v is None:
            out[k] = DEFAULTS[k]
        elif isinstance(v, str):
            out[k] = int(v, 0)
        elif isinstance(v, (int, float)):
            out[k] = int(v)
    return out
