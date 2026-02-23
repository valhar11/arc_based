# Trouver les offsets soi-même (reverse du binaire)

---

## En bref : quand et comment ?

### C’est quoi les offsets ?

Les **offsets** sont des **décalages en octets** qui disent au SDK *où* lire dans la mémoire du jeu :

- **Dans l’exe** : par exemple `UWORLD_PTR_BASE_OFF` = « à quelle adresse relative (par rapport à la base du .exe) est stocké le pointeur vers UWorld ».
- **Dans les structures** : par exemple `PERSISTENT_LEVEL_OFF` = « à quel décalage dans la structure UWorld se trouve le Level » ; `ROOT_COMPONENT_OFF` = « à quel décalage dans un Actor se trouve le composant position », etc.

Sans ces nombres, le SDK ne sait pas où chercher UWorld, Level, acteurs, santé, bones. Ils sont regroupés dans **`offsets.json`** (ou, à défaut, les valeurs par défaut dans `game_sdk/offsets.py`).

### Quand dois-je les trouver ?

- **Après une mise à jour du jeu** : le .exe change, les adresses dans le .data et parfois les structures changent → les anciens offsets ne marchent plus, il faut les **retrouver**.
- **La première fois** : soit tu utilises les valeurs déjà dans le projet (défaut ou `offsets.json` fourni), soit tu les trouves toi-même avec les outils ci‑dessous.

Tu n’as **pas** besoin de les recalculer à chaque lancement du jeu : une fois trouvés et mis dans `offsets.json`, ils restent valides tant que le jeu n’est pas patché.

### Comment, en 3 étapes (ordre recommandé)

| Étape | Outil | Quand l’utiliser |
|-------|--------|-------------------|
| **1** | **`find_offsets_live.py`** | Jeu **lancé et en partie** (pas au menu), driver `arc_mem` chargé. Le script lit le code du processus en direct, trouve les instructions qui chargent GWorld, valide la chaîne UWorld→Level→Acteurs et met à jour **`offsets.json`**. |
| **2** | **`find_offsets_reverse.py`** | Si le live ne donne rien : tu fais un **dump** du processus en partie (`arc_dump <PID> fichier`), puis tu lances le script sur ce fichier. Il fait la m

| **3** | **Ghidra / IDA (manuel)** | Si les scripts ne trouvent pas (exe protégé, schéma différent) : tu ouvres le .exe dans un désassembleur, tu cherches les accès à GWorld (pattern `48 8B 05 ...`), tu déduis l’offset .data et les offsets de structure, et tu les écris à la main dans **`offsets.json`**. |

Ensuite tu **vérifies** avec :

```bash
python3 offset_validator.py   # jeu en partie, driver chargé
```

Si le validateur est vert, le SDK (et ton ESP) utilisent les bons offsets. Ils sont lus au démarrage depuis **`offsets.json`** (voir `game_sdk/offsets.py` → `load_offsets()`).

**Dump Proton / coredump** : si le dump vient d’un jeu lancé sous Proton (Wine), les bases exe dans le fichier ne sont pas `0x140000000` (ex. `0x1850000`, `0x57e90000`). Le script essaie alors d’autres bases et peut trouver des refs, mais la chaîne UWorld échoue souvent : soit le pointeur GWorld est à 0 (dump au menu), soit la zone .data n’est pas lue correctement. Dans ce cas, privilégier **`find_offsets_live.py`** avec le jeu **en partie** et le driver chargé.

### Résumé du flux

```
[Jeu patché ou première fois]
        │
        ▼
  find_offsets_live.py  (jeu en partie + driver)
        │
        ├── OK → offsets.json mis à jour
        │
        └── échec → arc_dump <PID> dump.bin  puis  find_offsets_reverse.py dump.bin
                        │
                        ├── OK → offsets.json mis à jour
                        │
                        └── échec → reverse manuel (Ghidra/IDA) → éditer offsets.json à la main
        │
        ▼
  offset_validator.py  →  tout vert ? → mem_server + overlay OK
```

---

## 1. Prérequis

- **Dump mémoire** pris **en partie** (pas au menu), avec `arc_dump` :
  ```bash
  sudo ./kernel/arc_dump <PID> ~/dump_in_game
  ```
- **Python 3** + les scripts dans `dbug vers/` (dont `arc_dump_read.py`).

Optionnel : **Ghidra** ou **IDA** (ou x64dbg) pour ouvrir `PioneerGame.exe` et chercher manuellement les références à GWorld.

---

## 2. Méthode recommandée : script en LIVE (jeu en partie)

Dès que le jeu est **lancé et que tu es en partie** (pas au menu) :

```bash
cd "dbug vers"
python3 find_offsets_live.py
```

Ce script lit le **code exe du processus** via le driver (`/dev/arc_mem`), trouve les instructions `mov rax, [rip+disp32]`, calcule l’offset .data, puis **valide la chaîne UWorld** en lisant la mémoire live. Si un candidat est trouvé, **`offsets.json`** est mis à jour (UWorld, Level, Cluster). Ensuite lance `python3 offset_validator.py` pour confirmer.

**Prérequis :** jeu en partie, driver `arc_mem` chargé.

---

## 3. Méthode depuis le dump : find_offsets_reverse.py

Le script **`find_offsets_reverse.py`** :

1. Cherche dans le dump les instructions **`mov rax, [rip+disp32]`** (octets `48 8B 05 xx xx xx xx`) dans la zone code du exe.
2. À partir du déplacement `disp32`, calcule l’**offset en .data** où le pointeur (GWorld) est stocké.
3. Lit ce pointeur dans le dump et suit la chaîne **UWorld → Level → Cluster → Actors**.
4. Si une chaîne est valide (nombre d’acteurs raisonnable), met à jour **`offsets.json`**.

**Lancer :**

```bash
cd "dbug vers"
python3 find_offsets_reverse.py ~/dump_in_game
# ou en précisant la base du exe (souvent 0x140000000)
python3 find_offsets_reverse.py ~/dump_in_game 0x140000000
```

**Important :** le dump doit avoir été pris **en partie**. Si tu obtiens « Aucune chaîne UWorld valide », refais un dump une fois en jeu.

Ensuite, avec le **jeu lancé en partie** :

```bash
python3 offset_validator.py
```

Si tout est vert, relance le mem_server et l’overlay.

---

## 4. Méthode manuelle avec un désassembleur (Ghidra / IDA)

Si le script ne trouve rien (ex. pointeur chiffré, autre schéma), tu peux retrouver GWorld à la main.

### 3.1 Ouvrir le binaire

- **Ghidra** : File → Import File → choisir  
  `.../Arc Raiders/PioneerGame/Binaries/Win64/PioneerGame.exe`  
  (ou une copie du exe). Base d’image souvent **0x140000000** (vérifier dans les options d’import).
- **IDA** : ouvrir le même exe, laisser la base proposée (souvent 0x140000000).

### 3.2 Trouver GWorld / UWorld

Dans les jeux Unreal, **GWorld** est une variable globale qui pointe vers **UWorld**. Le code y accède souvent ainsi :

- **Pattern typique :**  
  `mov reg, [rip + offset]`  
  soit en bytes : `48 8B 05 xx xx xx xx` (rax), `48 8B 0D ...` (rcx), `48 8B 15 ...` (rdx), etc.

**Sous Ghidra :**

1. Search → Memory → chercher la séquence d’octets :  
   `48 8B 05 ?? ?? ?? ??`  
   (les `??` sont des wildcards selon le logiciel).
2. Repérer les endroits où le résultat est utilisé comme « monde » (accès à des champs type Level, acteurs, etc.).
3. L’**offset** que tu veux est l’adresse **dans l’image** où est stocké le pointeur chargé par cette instruction.  
   Pour `mov rax, [rip+disp32]` à l’adresse `instr` :  
   **adresse du pointeur** = `instr + 7 + disp32`  
   (7 = taille de l’instruction en bytes).  
   **Offset pour offsets.json** = cette adresse − base du module (ex. 0x140000000).

**Sous IDA :**

1. Recherche binaire (Alt+B) : `48 8B 05`.
2. Même idée : pour chaque hit, regarder l’opérande : IDA affiche souvent directement quelque chose comme `GWorld` ou l’adresse en .data.
3. L’**offset** = adresse de la donnée (où le pointeur est stocké) − base du module.

Tu mets ce nombre (en hex) dans **`offsets.json`** comme **`UWORLD_PTR_BASE_OFF`** (ex. `"0xDD29EE8"`).

### 3.3 Vérifier les offsets de structure (Level, Cluster)

Si après avoir mis à jour **UWORLD_PTR_BASE_OFF** le validateur ou l’ESP ne marchent toujours pas, les offsets **à l’intérieur** de UWorld/Level (ex. Level à +0x130, Cluster à +0x148) ont peut-être changé.

- Dans un dump SDK / headers Unreal du projet, ou sur des sites type **UnknownCheats**, cherche les noms de champs du type **UWorld**, **ULevel**, **LevelActorContainer** (ou équivalent).
- Les offsets typiques ressemblent à :
  - **PersistentLevel** dans UWorld (souvent 0x130, 0x128, 0x138).
  - **ActorCluster** ou liste d’acteurs dans Level (souvent 0x148, 0x140, 0x150).
- Tu peux aussi, dans Ghidra/IDA, suivre les utilisations du pointeur UWorld et regarder les décalages utilisés (ex. `[rax+0x130]`) pour deviner Level, puis pareil pour Cluster.

Tu mets ces valeurs dans **`offsets.json`** :

- **`PERSISTENT_LEVEL_OFF`**
- **`LEVEL_ACTOR_CLUSTER_OFF`**
- **`LEVEL_ACTOR_CONTAINER_ACTORS_OFF`** (souvent 0x90 pour le TArray)

Puis tu relances **`offset_validator.py`** (jeu en partie).

---

## 5. Utiliser le dump pour inspecter une adresse

Pour vérifier une adresse ou un offset à la main :

```bash
# Lire 64 octets à une adresse
python3 arc_dump_read.py ~/dump_in_game 0x140000000 64

# Lister les régions (pour savoir où est le .data / .text)
python3 arc_dump_read.py ~/dump_in_game --regions

# Chercher un pattern dans le exe
python3 arc_dump_read.py ~/dump_in_game --search "48 8B 05" --region 0x140000000
```

Ça aide à confirmer qu’un offset pointe bien vers une zone valide (ex. pointeur vers le heap).

---

## 6. Ordre recommandé

1. **Lancer le jeu et être en partie** (pas au menu).
2. Lancer **`find_offsets_live.py`** → met à jour **`offsets.json`** si un candidat est trouvé.
3. Lancer **`offset_validator.py`** pour confirmer.
4. Si rien en live : faire un **dump en partie** avec `arc_dump`, puis **`find_offsets_reverse.py`** sur ce dump.
5. Si toujours rien : reverse manuel avec Ghidra/IDA (voir section 4).
6. Une fois le validateur vert, relancer **mem_server** et l’**overlay**.

---

## 7. Référence rapide (offsets.json)

| Clé | Rôle |
|-----|------|
| `UWORLD_PTR_BASE_OFF` | Offset dans l’exe (.data) du pointeur vers UWorld (le plus critique après un patch). |
| `PERSISTENT_LEVEL_OFF` | Décalage dans UWorld pour obtenir le Level (souvent 0x130). |
| `LEVEL_ACTOR_CLUSTER_OFF` | Décalage dans Level pour la structure des acteurs (souvent 0x148). |
| `LEVEL_ACTOR_CONTAINER_ACTORS_OFF` | Décalage du TArray d’acteurs (souvent 0x90). |

Les autres champs (RootComponent, bones, santé, etc.) se trouvent de la même façon en suivant les structures depuis les headers Unreal ou en analysant le code qui accède aux acteurs/joueurs.
