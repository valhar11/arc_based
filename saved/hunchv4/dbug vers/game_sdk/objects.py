"""
Arc Raiders SDK – Objets et types pour l’ESP et les outils.
Toutes les classes/entités exposées par le moteur (UWorld, Level, Actor, etc.)
sont accessibles via ArcRaidersGame ; ici on définit les structures de données
pratiques pour développer un ESP ou un outil.
"""
from dataclasses import dataclass, field
from typing import Optional, Tuple, Dict, List

# Re-export des constantes de type acteur (pour usage ESP)
from .offsets import (
    EACTOR_PLAYER,
    EACTOR_CHEST,
    EACTOR_ARC_WASP,
    EACTOR_LOOT,
    EACTOR_TARGET,
    BONE_READ_INDICES,
    BONE_PARENTS,
)

# Noms des bones (pour dessin squelette / aim)
BONE_NAMES = {
    0: "root",
    1: "pelvis",
    2: "spine_1",
    3: "spine_2",
    4: "chest",
    5: "neck",
    6: "head",
    8: "clavicle_l",
    9: "upperarm_l",
    10: "lowerarm_l",
    11: "hand_l",
    42: "clavicle_r",
    43: "upperarm_r",
    44: "lowerarm_r",
    45: "hand_r",
    65: "thigh_l",
    66: "calf_l",
    67: "foot_l",
    69: "thigh_r",
    70: "calf_r",
    71: "foot_r",
}

# Types d’acteurs avec libellé pour l’ESP
ACTOR_TYPE_TO_LABEL = {
    EACTOR_PLAYER: "player",
    EACTOR_ARC_WASP: "bot",
    EACTOR_CHEST: "chest",
    EACTOR_LOOT: "loot",
    EACTOR_TARGET: "target",
}


@dataclass
class HealthInfo:
    """Santé + armure d’un acteur (joueur/bot)."""
    current: float
    max_health: float
    armor: float
    max_armor: float

    @property
    def is_alive(self) -> bool:
        return self.current > 0 and self.max_health > 0


@dataclass
class WorldRef:
    """Référence au monde (UWorld). Point d’entrée pour Level, GameInstance, View."""
    uworld_ptr: int


@dataclass
class LevelRef:
    """Niveau persistant (PersistentLevel). Contient le cluster d’acteurs."""
    level_ptr: int


@dataclass
class ActorInfo:
    """
    Tout ce qu’il faut pour afficher un acteur dans un ESP :
    position, type, santé (si joueur/bot), bones (si squelette), nom (si joueur).
    """
    ptr: int
    type_id: int
    type_name: str  # 'player' | 'bot' | 'chest' | 'loot' | 'target' | hex
    position: Optional[Tuple[float, float, float]]  # (x, y, z) monde
    health: Optional[HealthInfo] = None
    bones: Optional[Dict[int, Tuple[float, float, float]]] = None  # bone_idx -> (x,y,z) monde
    player_name: str = ""

    def is_player(self) -> bool:
        return self.type_id == EACTOR_PLAYER

    def is_bot(self) -> bool:
        return self.type_id == EACTOR_ARC_WASP

    def is_chest(self) -> bool:
        return self.type_id == EACTOR_CHEST

    def is_loot(self) -> bool:
        return self.type_id == EACTOR_LOOT

    def bone_screen_positions(self, world_to_screen_fn, screen_w=1920, screen_h=1080):
        """Retourne dict bone_idx -> (sx, sy) ou None si derrière la caméra."""
        if not self.bones:
            return {}
        out = {}
        for idx, (wx, wy, wz) in self.bones.items():
            pt = world_to_screen_fn((wx, wy, wz), screen_w, screen_h)
            if pt is not None:
                out[idx] = pt
        return out


@dataclass
class ViewState:
    """État de la caméra : matrice view-projection + résolution pour world-to-screen."""
    view_projection: Tuple[float, ...]  # 16 floats row-major
    screen_w: int = 1920
    screen_h: int = 1080


@dataclass
class LocalPlayerInfo:
    """Joueur local : position, santé, (optionnel) pawn ptr."""
    position: Optional[Tuple[float, float, float]]
    health: Optional[HealthInfo]
    pawn_ptr: int = 0


@dataclass
class WorldState:
    """
    Snapshot du monde pour une frame ESP : uworld, level, liste d’acteurs,
    joueur local, matrice view-projection. Tu peux tout calculer en un coup
    puis dessiner.
    """
    uworld_ptr: int
    level_ptr: int
    actors: List[ActorInfo] = field(default_factory=list)
    local_player: Optional[LocalPlayerInfo] = None
    view: Optional[ViewState] = None
