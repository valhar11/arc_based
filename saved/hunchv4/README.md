# Hunch v4 – Guide d’utilisation

Ce dépôt contient un **système ESP (radar/overlay) et aim-assist** pour **ARC Raiders**, basé sur la lecture mémoire du jeu et des modules noyau Linux.

---

## Structure du dépôt

```
hunchv4/
├── dbug vers/           # Version "debug" – scripts et noyau
│   ├── kernel/          # Modules noyau (lecture mémoire + hook souris)
│   ├── mem_server.py    # Serveur mémoire (données jeu → TCP/SHM)
│   ├── config_server.py # Serveur config HTTP (port 8080)
│   ├── esp_overlay.py   # Overlay ESP (dessins à l’écran)
│   ├── aim_assist_simple.py  # Aim assist (injection souris)
│   ├── config.html      # Interface web de configuration
│   ├── offsets.json     # Offsets mémoire (UWorld, Level, etc.) – à mettre à jour après un patch
│   ├── start.sh         # Lancer tout le système
│   └── stop.sh          # Arrêter tous les processus
└── Offsets/
    └── last_offsets     # Dump SDK / offsets (référence pour mem_server)
```

- **Offsets/last_offsets** : fichier de référence (structs C++ / type Unreal) utilisé pour les offsets en mémoire dans `mem_server.py`. Ne pas modifier sauf mise à jour du jeu.
- **dbug vers/** : tout le code exécutable (Python + noyau).

---

## Prérequis

- **Linux** (scripts et modules prévus pour Linux).
- **Python 3** avec : `cairo`, `PyGObject` (Gtk, GtkLayerShell), optionnel : `orjson`.
- **Jeu ARC Raiders** déjà lancé (le serveur détecte le PID via les threads « GameThread »).
- **Droits root** pour :
  - charger les modules noyau (`arc_mem`, `mouse_hook`) ;
  - ou utiliser le mode `/proc/mem` (lecture mémoire sans module).

Pour compiler les modules noyau :

- noyau Linux avec headers (ex. `linux-headers-$(uname -r)` ou équivalent) ;
- chaîne de build noyau (Makefile utilise `clang` par défaut).

---

## Démarrage rapide

### 1. Lancer le jeu

Ouvre **ARC Raiders** et laisse-le en jeu (menu ou en partie).

### 2. Démarrer le système

Depuis la racine du dépôt :

```bash
cd "dbug vers"
./start.sh
```

Au lancement, `start.sh` propose 4 modes :

| Choix | Mode | Description |
|-------|------|-------------|
| **1** | Normal | Modules visibles (`lsmod`), déchargeables avec `rmmod`. |
| **2** | Stealth | Modules cachés (lsmod/sys), décharge uniquement au reboot. |
| **3** | Déjà chargé | Utilise le module déjà chargé (pas d’`insmod`). |
| **4** | /proc/mem | Pas de module noyau, lecture via `/proc/<pid>/mem` (nécessite root). |

En mode **1** ou **2**, si les `.ko` n’existent pas, le script lance un `make` dans `kernel/`.

### 3. Interface de configuration

Une fois tout démarré :

- **Config ESP** : ouvrir dans un navigateur **http://localhost:8080**  
  (ou http://localhost:8080/config) pour afficher `config.html` et régler :
  - activation/couleurs des bots, joueurs, loot, containers ;
  - effets (bloom, pulse, trails, minimap) ;
  - types de containers, etc.

### 4. Arrêter le système

Dans un autre terminal (ou depuis le répertoire du projet) :

```bash
cd "dbug vers"
./stop.sh
```

Cela tue les processus Python (mem_server, config_server, esp_overlay, aim_assist) et nettoie le socket de commande. En mode **Normal**, tu peux ensuite décharger les modules à la main si besoin (`sudo rmmod arc_mem`, etc.).

---

## Rôles des composants

### mem_server.py

- Trouve le PID du jeu (process avec beaucoup de threads dont « GameThread »).
- Se connecte au **lecteur mémoire** :
  - **arcmem** : device `/dev/arc_mem` (module `arc_mem.ko`) ;
  - **proc** : `/proc/<pid>/mem` (root) ;
  - ou autres modes si ajoutés (kernel, genl, etc.).
- Lit en continu : monde (UWorld), acteurs (joueurs, bots, loot, containers), positions, os (bones), santé, et projette en world-to-screen.
- **Sorties** :
  - **TCP** : `127.0.0.1:5555` – flux JSON (acteurs, joueur local, stats) pour l’overlay et l’aim assist ;
  - **Socket de commande** : `/tmp/mem_server_cmd.sock` (ex. `spawn_dummy`, `despawn_dummy`) ;
  - optionnel : **shared memory** (`--shm`) pour un client basse latence.

Variables d’environnement utiles (exemples) :  
`MEMSERVER_TARGET_FPS`, `MEMSERVER_READ_FPS`, `MEMSERVER_NICE`, `MEMSERVER_CPU_AFFINITY`, etc.

### config_server.py

- Serveur HTTP sur le **port 8080**.
- Sert `config.html` et enregistre la config dans `.esp_config.json` (dans le même répertoire que le script).
- Expose par exemple :
  - `GET /config` → page de config ;
  - `GET /detected_containers` → JSON des containers détectés ;
  - `POST /save_config` → sauvegarde de la config ;
  - `POST /spawn_dummy`, `POST /despawn_dummy` → commandes dummy pour les tests.
- Peut pousser la config vers un module noyau (si présent) et vers l’overlay (UDP 5560).

### esp_overlay.py

- Overlay graphique (GTK + GtkLayerShell) qui dessine par-dessus le jeu.
- Se connecte au **mem_server** en TCP (127.0.0.1:5555) et affiche :
  - joueurs, bots, loot, containers ;
  - squelettes (bones), barres de vie, etc.
- Lit la config depuis `.esp_config.json` (chemin peut être différent selon l’env – voir la variable `CONFIG_FILE` dans le script).

### aim_assist_simple.py

- Se connecte au mem_server (TCP 5555) pour récupérer les bones (head/chest/pelvis) des cibles.
- Utilise le **module noyau** exposé sous `/proc/aim_inject` pour injecter des mouvements souris (activation par touche/config).
- Config : `.esp_config.json` (FOV, distance max, lissage, bone cible, keybind, etc.).

### kernel/

- **arc_mem.ko** / **arc_mem_stealth.ko** : lecture (et optionnellement écriture) mémoire du processus cible via `/dev/arc_mem` (IOCTL).
- **mouse_hook.ko** / **mouse_hook_stealth.ko** : hook d’injection souris pour l’aim assist (`/proc/aim_inject`).

Compilation :

```bash
cd "dbug vers/kernel"
make
```

Chargement manuel (exemple mode normal) :

```bash
sudo insmod arc_mem.ko
sudo insmod mouse_hook.ko
```

---

## Fichier de config (.esp_config.json)

Créé/modifié par l’interface **http://localhost:8080** (ou écrit à la main). Il contient par exemple :

- `bots`, `players`, `loot`, `containers` : activés, couleurs, formes, tailles, distances max ;
- `effects` : bloom, pulse, trails, minimap ;
- `aimassist` : FOV, smoothness, bone (head/chest/pelvis), keybind, etc. ;
- `container_types` : noms personnalisés pour les types de containers.

Les scripts Python (overlay, aim assist) rechargent cette config périodiquement ou au démarrage.

---

## Dummies de test

Le mem_server peut injecter des « dummies » (cibles fictives) pour tester l’ESP / l’aim assist sans joueurs réels :

- **Via l’UI** : boutons Spawn/Despawn dummy dans config.html (appels POST vers config_server).
- **En ligne de commande** :  
  `echo spawn_dummy | nc -u -w1 /tmp/mem_server_cmd.sock`  
  (ou script équivalent envoyant le message au socket Unix du mem_server).

---

## Mise à jour après un patch du jeu (build changé)

Quand le jeu est mis à jour, les **offsets en mémoire** (UWorld, Level, acteurs, etc.) changent souvent. Tout est centralisé dans **`dbug vers/offsets.json`** : le mem_server charge ce fichier au démarrage.

### 1. Vérifier que les offsets sont cassés

En jeu (en partie), lance :

```bash
cd "dbug vers"
python3 offset_validator.py
```

Si tu vois `[FAIL] UWorld ptr base...` → les offsets doivent être mis à jour.

### 2. Trouver les nouveaux offsets

**Option A – Communauté / SDK**  
Récupérer les offsets du build actuel (forums, SDK Unreal, dumps communautaires) et les recopier dans **`offsets.json`** (en hex, ex. `"0xDD29EE8"`).

**Option B – Scan en direct (jeu lancé, en partie)**  
Le script tente de retrouver UWorld en scannant la mémoire :

```bash
cd "dbug vers"
python3 find_uworld_offset.py
```

S’il trouve un candidat, il met à jour **`offsets.json`** automatiquement. Relance ensuite `offset_validator.py` pour confirmer.

**Option C – Reverse depuis le dump (recommandé)**  
1. Dump en partie : `sudo ./kernel/arc_dump <PID> ~/dump_in_game`  
2. Lancer le script qui cherche les instructions qui chargent GWorld dans le code :  
   `python3 find_offsets_reverse.py ~/dump_in_game`  
   (voir **`REVERSE_OFFSETS.md`** pour la méthode détaillée et le reverse manuel avec Ghidra/IDA.)  
3. Si des candidats sont trouvés, **`offsets.json`** est mis à jour automatiquement.

**Option D – Dump + analyse manuelle**  
`python3 arc_dump_read.py ~/dump_in_game --find-uworld` ou `--suggest-uworld`, puis éditer **`offsets.json`**.

### 3. Après mise à jour des offsets

- Relancer **`offset_validator.py`** : tout doit être vert.
- Relancer **mem_server** puis l’overlay (ou `./start.sh`) : l’ESP doit refonctionner.

Les autres offsets (Level, Cluster, RootComponent, bones, etc.) peuvent aussi changer. S’ils sont connus (SDK / communauté), mets-les dans **`offsets.json`** ; sinon il faudra les retrouver par reverse ou en comparant avec un build précédent.

---

## Dépannage rapide

| Problème | Piste |
|----------|--------|
| « Game not found » | Lancer ARC Raiders avant `start.sh`, et laisser un processus avec beaucoup de threads (ex. en jeu). |
| « /dev/arc_mem not found » | Charger le module : `cd "dbug vers/kernel" && make && sudo insmod arc_mem.ko`. Choisir le mode 1 ou 2 dans `start.sh`. |
| « Kernel module not loaded » (aim assist) | Charger le hook souris : `sudo insmod mouse_hook.ko` (depuis `kernel/`). |
| Overlay ne s’affiche pas | Vérifier que GtkLayerShell est installé et que l’environnement (Wayland/Hyprland, etc.) le supporte ; vérifier que `esp_overlay.py` se connecte bien au TCP 5555. |
| Config non prise en compte | Vérifier le chemin de `.esp_config.json` dans chaque script (config_server, esp_overlay, aim_assist) et que le serveur config tourne sur 8080. |
| Offsets invalides / ESP vide après patch | Voir la section **Mise à jour après un patch du jeu** : mettre à jour `dbug vers/offsets.json` puis relancer `offset_validator.py` et le mem_server. |

---

## Résumé des commandes utiles

```bash
# Démarrer tout (depuis la racine du repo)
cd "/home/valrianlibert/dev/hunchv4/dbug vers"
./start.sh

# Arrêter tout
./stop.sh

# Compiler les modules noyau uniquement
cd kernel && make

# Config dans le navigateur
xdg-open http://localhost:8080
# ou
curl http://localhost:8080/config
```

---

*Ce dépôt est destiné à un usage éducatif / recherche. Vérifier les conditions d’utilisation du jeu et les lois applicables avant toute utilisation en ligne.*
