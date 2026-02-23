# Arc Raiders Game SDK

SDK pour lire la structure mémoire du jeu **Arc Raiders** (UWorld, Level, acteurs, position, santé, bones). Utilisable avec le driver **arc_mem** (ou tout lecteur mémoire exposant `read_memory(addr, size)`).

## Prérequis

- **Lecteur mémoire** : par exemple `ArcMemClient` (ouvre `/dev/arc_mem`) avec le module kernel chargé, ou tout objet qui implémente `read_memory(addr, size) -> bytes`.
- **Offsets** : le SDK lit les décalages (UWorld, Level, acteurs, santé, bones, etc.) dans **`offsets.json`** (à la racine de `dbug vers/`) ; s’il n’existe pas, il utilise les valeurs par défaut dans `offsets.py`.
  - **D’où viennent ces nombres ?** Ils viennent du reverse du jeu (adresses dans l’exe + décalages dans les structures Unreal). Tu dois les **retrouver après chaque patch** du jeu. Voir **[REVERSE_OFFSETS.md](../REVERSE_OFFSETS.md)** en haut du projet : il explique **quand** (après une MAJ) et **comment** les trouver (`find_offsets_live.py`, `find_offsets_reverse.py`, ou manuel avec Ghidra/IDA), puis comment vérifier avec `offset_validator.py`.

## Installation

Aucune dépendance particulière. Depuis la racine du projet (`dbug vers/`) :

```python
import sys
sys.path.insert(0, "/chemin/vers/dbug vers")

from arc_mem_client import ArcMemClient
from game_sdk import ArcRaidersGame
```

## Utilisation

```python
from arc_mem_client import ArcMemClient
from game_sdk import ArcRaidersGame

# Connexion au driver + cible (PID du jeu)
reader = ArcMemClient()
reader.set_target(pid_du_jeu)

# Créer le SDK (charge offsets.json automatiquement)
game = ArcRaidersGame(reader)

# Monde et niveau
uworld = game.get_uworld()
level = game.get_level(uworld)
cluster = game.get_actor_cluster(level)
actors, count = game.get_actors(cluster)

# Exemples par acteur
for actor in actors[:50]:
    pos = game.get_actor_position(actor)
    typ = game.get_actor_type_name(actor)  # 'player', 'bot', 'chest', 'loot', ...
    health = game.get_actor_health(actor)   # (current, max, armor, max_armor) ou None
    if pos:
        print(typ, pos, health)

# Joueur local
pawn = game.get_local_player_pawn(uworld)
if game.is_valid_ptr(pawn):
    pos = game.get_actor_position(pawn)
    health = game.get_actor_health(pawn)

# World-to-screen (pour overlay / ESP)
vp = game.get_view_projection_matrix(uworld)
if vp:
    screen_xy = game.world_to_screen((x, y, z), vp, screen_w=1920, screen_h=1080)

# Bones (squelette) pour un acteur
bones = game.get_actor_bones(actor, world_positions=True)
# bones[idx] = (x, y, z) en monde pour les indices BONE_HEAD, BONE_CHEST, etc.
```

## SDK pour ESP : classes et objets

Le SDK expose **toutes les classes/objets** du jeu (UWorld, Level, Actor, santé, bones, view). Pour une référence complète et des exemples ESP, voir **[SDK_REFERENCE.md](SDK_REFERENCE.md)**.

**Objets typés** (dans `game_sdk.objects`) : `ActorInfo`, `HealthInfo`, `WorldState`, `ViewState`, `LocalPlayerInfo`, `BONE_NAMES`.

**Helpers tout-en-un pour l’ESP :**

- **`get_actor_info(actor, include_bones=True)`** → `ActorInfo` (position, type, santé, bones, nom).
- **`get_world_state(screen_w, screen_h, max_actors=5000)`** → `WorldState` (uworld, level, liste d’`ActorInfo`, joueur local, matrice view). Idéal pour une frame d’overlay en un appel.

```python
from game_sdk import ArcRaidersGame, ActorInfo, WorldState

state = game.get_world_state(1920, 1080)
for actor in state.actors:
    if actor.type_name in ("player", "bot", "chest", "loot"):
        # dessiner selon actor.position, actor.health, actor.bones, actor.player_name
```

## API principale (ArcRaidersGame)

| Méthode | Description |
|--------|-------------|
| `get_uworld()` | Pointeur UWorld (GWorld) |
| `get_level(uworld)` | PersistentLevel |
| `get_actor_cluster(level)` | LevelActorContainer |
| `get_actors(cluster, max_count=5000)` | Liste de pointeurs d’acteurs |
| `get_actor_info(actor, include_bones=True)` | **ActorInfo** (position, type, santé, bones, nom) pour ESP |
| `get_world_state(screen_w, screen_h, max_actors=5000)` | **WorldState** (monde + acteurs + vue) pour ESP |
| `get_actor_position(actor)` | (x, y, z) monde |
| `get_actor_type(actor)` | Type ID (EACTOR_*) |
| `get_actor_type_name(actor)` | `'player'`, `'bot'`, `'chest'`, `'loot'`, `'target'` ou hex |
| `get_actor_health(actor)` | (current, max, armor, max_armor) ou None |
| `get_local_player_pawn(uworld)` | Pawn du joueur local (ViewTarget) |
| `get_view_projection_matrix(uworld)` | Matrice 4x4 view-projection |
| `world_to_screen(pos, vp, screen_w, screen_h)` | Projection monde → écran |
| `get_actor_bones(actor, world_positions=True)` | Positions (ou transforms) des bones |
| `get_player_name(player_state)` | Nom du joueur (depuis PlayerState) |

## Constantes (game_sdk.offsets)

- **EACTOR_*** : `EACTOR_PLAYER`, `EACTOR_ARC_WASP`, `EACTOR_CHEST`, `EACTOR_LOOT`, `EACTOR_TARGET`
- **Bone indices** : `BONE_HEAD`, `BONE_CHEST`, `BONE_PELVIS`, etc. ; `BONE_READ_INDICES`, `BONE_PARENTS`
- **load_offsets(path)** : charge `offsets.json` (ou autre fichier) et retourne un dict d’offsets.

## Fichiers

| Fichier | Rôle |
|---------|------|
| `offsets.py` | Chargement des offsets (JSON) et constantes (EACTOR, BONE) |
| `arc_raiders.py` | Classe `ArcRaidersGame` et logique monde/acteurs/santé/bones |
| `objects.py` | Types pour l’ESP : ActorInfo, HealthInfo, WorldState, ViewState, LocalPlayerInfo, BONE_NAMES |
| `SDK_REFERENCE.md` | **Référence de toutes les classes et objets** du jeu pour développer l’ESP |
| `__init__.py` | Export du SDK et des constantes |
| `README.md` | Cette doc |

## GameInstance (décryptage)

Le SDK déchiffre le **GameInstance** depuis UWorld (pour `get_local_player_pawn`). Deux variantes :

- **Original** (défaut) : déchiffrement avec `BASE+0xAFBEF70` (shuffle + ROL16 + XOR).
- **Steam** : `ArcRaidersGame(reader, use_steam_gi_decrypt=True)` pour la variante Steam (uworld+0x2F0, shuffle 0x72, ROL16 15, XOR).

Si le joueur local n’est pas trouvé, essayer l’autre variante ou vérifier les offsets après un patch.
