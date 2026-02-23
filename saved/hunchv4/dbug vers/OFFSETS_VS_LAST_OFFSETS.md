# Comparaison offsets.json vs Offsets/last_offsets

`last_offsets` est un SDK/dump de structures (headers style C++). Voici la correspondance avec ton **offsets.json** (build actuel).

## Correspondances

| offset.json | last_offsets | Note |
|-------------|--------------|------|
| **ROOT_COMPONENT_OFF 0x220** | `SceneComponent* RootComponent; // 0x220` (Actor) | OK |
| **PLAYER_NAME_LENGTH_OFF 1080** / **PLAYER_NAME_PRIVATE_OFF 1088** | Non cherché dans le SDK (PlayerState) | Tu les as donnés pour le build actuel |
| **LEVEL_ACTOR_CLUSTER_OFF 0x138** (ancienne chaîne) | Level: `LevelActorContainer* ActorCluster; // 0x148` | Le SDK donne **0x148** pour ActorCluster. Tu utilises la chaîne Levels (0x230 / level+0x108) pour le build actuel. |
| **LEVEL_ACTOR_CONTAINER_ACTORS_OFF 0x90** | TArray typique: Data à +0, Count à +8 | OK pour un TArray |

## Différences (build actuel vs last_offsets)

| offset.json (actuel) | last_offsets (SDK) | Interprétation |
|----------------------|-------------------|----------------|
| **LOCAL_PLAYERS_OFF 0xF8** | `Array LocalPlayers; // 0xf0` (GameInstance) | SDK = **0xF0**. Tu as **0xF8** (build mis à jour, décalage +8). |
| **PLAYER_CONTROLLER_OFF 0xA0** | `PlayerController* PlayerController; // 0x98` (LocalPlayer) + `PlayerCameraManager* CameraManager; // 0xa0` (PlayerController) | SDK: LocalPlayer→PlayerController à **0x98**, PlayerController→CameraManager à **0xA0**. Tu as LocalPlayer→PlayerController = **0xA0** → build actuel a décalé. |
| **VIEW_TARGET_OFF 0x1C30** | `TViewTarget ViewTarget; // 0xc40` (PlayerCameraManager) | SDK = **0xC40**. Tu as **0x1C30** (camera manager + 0x10, build actuel). |
| **UWORLD_PTR_BASE_OFF 0xDD29EE8** | Pas une structure dans le SDK (c’est un RVA dans l’exe) | OK, vient du reverse. |
| **UWORLD_LEVELS_ARRAY_OFF 0x230** / **LEVEL_ACTORS_ARRAY_OFF 0x108** | Pas trouvé tel quel dans last_offsets. Le SDK montre Level avec **ActorCluster à 0x148** (chaîne PersistentLevel → Cluster → Actors). | Ton build actuel utilise la chaîne **Levels TArray (UWorld+0x230) → Level[0] → Actors (level+0x108)**. |

## Résumé

- **last_offsets** reflète un SDK (probablement même version que l’ancien dump) : GameInstance LocalPlayers à **0xF0**, LocalPlayer PlayerController à **0x98**, ViewTarget à **0xC40**, Level avec ActorCluster à **0x148**.
- **offsets.json** est aligné sur le **build actuel** que tu as décrit : LocalPlayers **0xF8**, PlayerController **0xA0**, ViewTarget/Camera **0x1C30**, et la chaîne **Levels @ 0x230** + **Actors @ level+0x108**.

Donc les offsets **ne correspondent pas** entièrement à `last_offsets` : c’est voulu, ils correspondent au build mis à jour. Pour retrouver l’ancien layout, utiliser **offsets_old.json**.
