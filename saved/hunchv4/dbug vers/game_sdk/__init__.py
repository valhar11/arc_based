"""
Arc Raiders Game SDK.
Use with any memory reader (e.g. arc_mem_client.ArcMemClient).
Référence complète des classes/objets : voir SDK_REFERENCE.md.
"""
from .offsets import (
    load_offsets,
    DEFAULTS,
    EACTOR_PLAYER,
    EACTOR_CHEST,
    EACTOR_ARC_WASP,
    EACTOR_LOOT,
    EACTOR_TARGET,
    BONE_PARENTS,
    BONE_READ_INDICES,
    BONE_OUTPUT_INDICES,
)
from .arc_raiders import ArcRaidersGame
from .objects import (
    HealthInfo,
    ActorInfo,
    ViewState,
    LocalPlayerInfo,
    WorldState,
    BONE_NAMES,
    ACTOR_TYPE_TO_LABEL,
)

__all__ = [
    "ArcRaidersGame",
    "load_offsets",
    "DEFAULTS",
    "EACTOR_PLAYER",
    "EACTOR_CHEST",
    "EACTOR_ARC_WASP",
    "EACTOR_LOOT",
    "EACTOR_TARGET",
    "BONE_PARENTS",
    "BONE_READ_INDICES",
    "BONE_OUTPUT_INDICES",
    "HealthInfo",
    "ActorInfo",
    "ViewState",
    "LocalPlayerInfo",
    "WorldState",
    "BONE_NAMES",
    "ACTOR_TYPE_TO_LABEL",
]
