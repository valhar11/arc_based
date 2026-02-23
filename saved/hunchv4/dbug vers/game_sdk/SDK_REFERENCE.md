# Référence SDK Arc Raiders – Classes et objets

Ce document liste **toutes les classes et objets** utilisables dans Arc Raiders pour développer un ESP ou un outil (lecture mémoire via le driver `arc_mem`).

---

## 1. Chaîne d’accès principale (monde → acteurs)

```
GWorld (BASE + UWORLD_PTR_BASE_OFF)
  └── UWorld
        ├── PersistentLevel  →  Level
        │     └── LevelActorContainer (cluster)
        │           └── TArray<AActor*>  →  liste d’acteurs
        ├── GameInstance (déchiffré)  →  LocalPlayers[0]  →  PlayerController  →  ViewTarget (pawn local)
        └── CachedViewInfo  →  matrice view-projection 4x4
```

| Objet | Rôle | Comment l’obtenir | Champs utiles ESP |
|-------|------|-------------------|-------------------|
| **GWorld** | Pointeur global vers UWorld | `BASE + UWORLD_PTR_BASE_OFF` (lecture indirecte) | — |
| **UWorld** | Monde Unreal (niveau + instance + vue) | `game.get_uworld()` | — |
| **PersistentLevel** | Niveau chargé | `game.get_level(uworld)` | — |
| **LevelActorContainer** | Cluster contenant les acteurs | `game.get_actor_cluster(level)` | — |
| **TArray acteurs** | Liste de pointeurs `AActor*` | `game.get_actors(cluster, max_count=5000)` | Liste de ptr pour boucle ESP |
| **GameInstance** | Instance de jeu (déchiffrée) | `game.get_game_instance(uworld)` | LocalPlayers, etc. |
| **LocalPlayers[0]** | Joueur local | via GameInstance + `LOCAL_PLAYERS_OFF` | — |
| **PlayerController** | Contrôleur du joueur | LocalPlayer + `PLAYER_CONTROLLER_OFF` | — |
| **ViewTarget** | Pawn du joueur local (camera target) | PlayerController + `VIEW_TARGET_OFF` | Position, santé |
| **CachedViewInfo** | Matrice view-projection | `game.get_view_projection_matrix(uworld)` | World-to-screen |

---

## 2. Acteur (AActor / Pawn)

Chaque élément du niveau (joueur, bot, coffre, loot, cible) est un **acteur**. On lit son type, sa position, sa santé, son squelette.

| Concept | Rôle | Méthode / offset | Utile pour ESP |
|--------|------|-------------------|----------------|
| **Actor ptr** | Pointeur vers l’acteur | Élément de `get_actors()` | Clé pour toutes les lectures |
| **RootComponent** | Composant racine (position) | `actor + ROOT_COMPONENT_OFF` | — |
| **RelativeLocation** | Position monde (x,y,z) | RootComponent + `POS_OFF` (24 bytes, 3× double) | `get_actor_position(actor)` |
| **ClassDefaultObject** | Type d’acteur (FName ID) | `actor + CLASS_DEFAULT_OBJECT_OFF` (mask 0xFFFF0000) | `get_actor_type()` / `get_actor_type_name()` |
| **HealthComponent** | Vie + armure | `actor + HEALTH_COMPONENT_OFF` | `get_actor_health(actor)` |
| **PlayerState** | Nom du joueur (pour pawns joueur) | `actor + PLAYER_STATE_OFF` | `get_player_name(player_state)` |
| **Mesh** | SkeletalMeshComponent / EmbarkMesh | `MESH_COMPONENT_OFF` ou `EMBARK_MESH_OFF` | `get_actor_mesh()` → bones |
| **Bones** | Transforms squelette (déchiffrés) | Mesh + BONE_* offsets | `get_actor_bones(actor, world_positions=True)` |

---

## 3. Types d’acteurs (EACTOR_*)

Identifiants dérivés du **ClassDefaultObject** (mask `0xFFFF0000`) :

| Constante | Valeur | Libellé | Usage ESP |
|-----------|--------|---------|-----------|
| `EACTOR_PLAYER` | `0x010E0000` | Joueurs | Position, santé, bones, nom |
| `EACTOR_ARC_WASP` | `0x000A0000` | Bots (Arc/Wasp) | Position, santé, bones |
| `EACTOR_CHEST` | `0x00080000` | Coffres / containers | Position, type container |
| `EACTOR_LOOT` | `0x000C0000` | Loot au sol | Position |
| `EACTOR_TARGET` | `0x010A0000` | Cible (shooting range) | Optionnel |

Dans le SDK : `get_actor_type(actor)` → int ; `get_actor_type_name(actor)` → `'player'` | `'bot'` | `'chest'` | `'loot'` | `'target'` | hex.

---

## 4. Bones (squelette)

Pour **joueurs** et **bots** : squelette avec indices fixes (Unreal).

| Indice | Nom | Usage ESP |
|--------|-----|-----------|
| 0 | root | Base |
| 1 | pelvis | Bassin |
| 2–4 | spine_1, spine_2, chest | Tronc |
| 5–6 | neck, head | Tête (aim, box) |
| 8–11 | clavicle_l → hand_l | Bras gauche |
| 42–45 | clavicle_r → hand_r | Bras droit |
| 65–67 | thigh_l, calf_l, foot_l | Jambe gauche |
| 69–71 | thigh_r, calf_r, foot_r | Jambe droite |

Constantes dans `offsets` : `BONE_HEAD`, `BONE_CHEST`, `BONE_PELVIS`, etc.  
Liste pour lecture : `BONE_READ_INDICES`. Parent pour hiérarchie : `BONE_PARENTS`.  
Noms : `game_sdk.objects.BONE_NAMES`.

---

## 5. Santé et armure

Structure lue depuis **HealthComponent** (`actor + HEALTH_COMPONENT_OFF`) :

- Armure actuelle / max : offsets dans le bloc (ex. `ARMOR_OFF`, 0x8).
- Vie : `CACHED_HEALTH_OFF` / 0x518 (current), 0x1B8 (max).

`get_actor_health(actor)` retourne `(current, max_health, armor, max_armor)` ou `None`.  
Pour l’ESP : utiliser le type **HealthInfo** (`game_sdk.objects`) ou le tuple.

---

## 6. World-to-screen

- **Entrée** : position monde `(x, y, z)`, matrice view-projection 4×4 (16 floats row-major), résolution écran.
- **Sortie** : `(screen_x, screen_y)` ou `None` si derrière la caméra.

Méthode : `ArcRaidersGame.world_to_screen(world_pos, vp_matrix, screen_w, screen_h)` (statique).  
La matrice vient de `get_view_projection_matrix(uworld)`.

---

## 7. Objets typés pour l’ESP (`game_sdk.objects`)

| Classe | Rôle |
|--------|------|
| **HealthInfo** | `current`, `max_health`, `armor`, `max_armor` ; `.is_alive` |
| **ActorInfo** | `ptr`, `type_id`, `type_name`, `position`, `health`, `bones`, `player_name` ; `.is_player()`, `.is_bot()`, `.bone_screen_positions(w2s_fn, w, h)` |
| **ViewState** | `view_projection`, `screen_w`, `screen_h` |
| **LocalPlayerInfo** | `position`, `health`, `pawn_ptr` |
| **WorldState** | `uworld_ptr`, `level_ptr`, `actors: List[ActorInfo]`, `local_player`, `view` |

---

## 8. Méthodes “tout-en-un” pour l’ESP

- **`game.get_actor_info(actor, include_bones=True)`**  
  Retourne un **ActorInfo** (position, type, santé, bones, nom). Une seule structure par acteur pour dessiner.

- **`game.get_world_state(screen_w, screen_h, max_actors=5000)`**  
  Snapshot complet : UWorld, Level, liste d’**ActorInfo**, **LocalPlayerInfo**, **ViewState**. Idéal pour une boucle de rendu ESP en une fois.

Exemple boucle ESP :

```python
from arc_mem_client import ArcMemClient
from game_sdk import ArcRaidersGame

reader = ArcMemClient()
reader.set_target(pid_jeu)
game = ArcRaidersGame(reader)

state = game.get_world_state(screen_w=1920, screen_h=1080)
if not state.view:
    return

vp = state.view.view_projection
def w2s(pos):
    return game.world_to_screen(pos, vp, state.view.screen_w, state.view.screen_h)

for actor in state.actors:
    if not actor.position:
        continue
    pt = w2s(actor.position)
    if pt is None:
        continue
    sx, sy = pt
    # Dessiner selon actor.type_name : 'player', 'bot', 'chest', 'loot'
    if actor.is_player() or actor.is_bot():
        bones_2d = actor.bone_screen_positions(w2s, state.view.screen_w, state.view.screen_h)
        # Dessiner squelette, barre de vie, etc.
```

---

## 9. Fichiers du SDK

| Fichier | Rôle |
|---------|------|
| `offsets.py` | Chargement `offsets.json`, constantes EACTOR_*, BONE_* |
| `arc_raiders.py` | Classe `ArcRaidersGame` (get_uworld, get_level, get_actors, get_actor_info, get_world_state, world_to_screen, …) |
| `objects.py` | Types pour l’ESP : ActorInfo, HealthInfo, WorldState, ViewState, LocalPlayerInfo, BONE_NAMES |
| `SDK_REFERENCE.md` | Cette référence |

---

## 10. D’où viennent les offsets ?

Ils viennent du **reverse du binaire** (ou d’une communauté qui les a trouvés). Quand le jeu est **patché**, les adresses et parfois les structures changent → il faut **retrouver** les offsets. Le projet fournit :

- **`find_offsets_live.py`** : jeu en partie + driver → cherche dans le code du processus et met à jour `offsets.json`.
- **`find_offsets_reverse.py`** : sur un dump mémoire pris en partie → même idée.
- **Ghidra/IDA** : si les scripts échouent, reverse manuel (pattern GWorld, décalages UWorld/Level/…).

Détail complet : **REVERSE_OFFSETS.md** à la racine de `dbug vers/` (quand / comment / ordre des étapes).

---

## 11. Offsets principaux (rappel)

Voir `offsets.json` et `offsets.DEFAULTS`. Clés utiles :

- `BASE`, `UWORLD_PTR_BASE_OFF`
- `PERSISTENT_LEVEL_OFF`, `LEVEL_ACTOR_CLUSTER_OFF`, `LEVEL_ACTOR_CONTAINER_ACTORS_OFF`
- `ROOT_COMPONENT_OFF`, `POS_OFF`, `CLASS_DEFAULT_OBJECT_OFF`
- `HEALTH_COMPONENT_OFF`, `ARMOR_OFF`, `CACHED_HEALTH_OFF`
- `PLAYER_STATE_OFF`, `PLAYER_NAME_LENGTH_OFF`, `PLAYER_NAME_PRIVATE_OFF`
- `LOCAL_PLAYERS_OFF`, `PLAYER_CONTROLLER_OFF`, `VIEW_TARGET_OFF`
- `CACHED_VIEW_INFO_OFF`
- `MESH_COMPONENT_OFF`, `EMBARK_MESH_OFF`, `COMPONENT_TO_WORLD_OFF`, `BONE_ENCRYPTED_OFF`, `BONE_LOD_IDX_OFF`

Après un patch du jeu, **retrouver** les offsets (voir **REVERSE_OFFSETS.md**) puis mettre à jour `offsets.json`.
