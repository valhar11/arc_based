# Cheat Engine + driver arc_mem (mode kernel) sur Linux

## Contexte

- **Cheat Engine sur Linux** : il n’y a pas de mode kernel intégré comme sous Windows (dbk). CE tourne généralement sous Wine.
- Ton **driver `arc_mem_stealth.ko`** expose `/dev/arc_mem` et permet de lire/écrire la mémoire d’un processus (équivalent “kernel mode” sous Linux) sans ptrace.
- **Arc Raiders** : pour le dumper et analyser la mémoire, tu peux soit utiliser directement tes outils (driver + `arc_dump`), soit passer par un pont pour CE.

---

## 1. Lancer le driver (mode kernel)

```bash
cd "dbug vers/kernel"
make arc_mem_stealth.ko arc_dump
sudo insmod arc_mem_stealth.ko
```

Vérifier que le device est là (le module stealth n’apparaît pas dans `lsmod`) :

```bash
ls -la /dev/arc_mem
# crw-rw-rw- 1 root root 10, ... /dev/arc_mem
```

**Attention (stealth)** : avec `arc_mem_stealth.ko`, `rmmod` ne fonctionne pas. Pour décharger il faut redémarrer.

---

## 2. Dumper Arc Raiders avec le driver (sans CE)

C’est la méthode la plus simple et elle utilise déjà le “kernel mode” (le driver).

1. Lance **Arc Raiders** (Proton / Steam ou autre).
2. Récupère le PID du processus du jeu (ex. `PioneerGame` ou le binaire principal) :

   ```bash
   pgrep -a -f PioneerGame
   # ou
   ps aux | grep -i arc
   ```

3. Dump complet (en partie, pas au menu) :

   ```bash
   cd "dbug vers/kernel"
   sudo ./arc_dump <PID> ~/arc_raiders_dump.bin
   ```

4. Ensuite tu peux utiliser tes scripts existants sur ce dump :

   ```bash
   cd "dbug vers"
   python3 arc_dump_read.py ~/arc_raiders_dump.bin --regions
   python3 find_offsets_reverse.py ~/arc_raiders_dump.bin
   ```

Tu n’as pas besoin de Cheat Engine pour faire ce dump : tout passe par le driver.

---

## 3. Utiliser Cheat Engine avec le driver (pont CE ↔ driver)

Sous Linux, CE ne peut pas charger un driver ni attacher nativement à un processus Linux. Pour que CE “passe” par ton driver, il faut un **pont** :

- Un **démon** (Python) qui ouvre `/dev/arc_mem`, lit/écrit la mémoire et peut faire un dump.
- Un **plugin Lua** dans CE qui se connecte à ce démon (socket TCP) et envoie : set PID, read, write, dump.

### 3.1 Démarrer le pont

```bash
cd "dbug vers"
sudo python3 arc_ce_bridge.py
```

(Sudo pour accéder à `/dev/arc_mem`.)

Le pont écoute sur `127.0.0.1:31337`. Tu peux ensuite dans CE charger le script Lua et utiliser les boutons pour définir le PID (du jeu Arc Raiders), lire/écrire et lancer un dump.

### 3.2 Dans Cheat Engine

1. Ouvre Cheat Engine (sous Wine si besoin).
2. Menu **Table** → **Show Cheat Table** (ou crée une table).
3. **Script** (Ctrl+Alt+S) : charge le fichier `arc_ce_plugin.lua` (à placer dans ton répertoire CE/scripts ou à exécuter via “Execute script”).
4. Dans le script :
   - Entre le **PID** du processus Arc Raiders (récupéré avec `pgrep` / `ps`).
   - Clique sur **Set PID** pour que le pont cible ce processus.
   - **Dump** envoie une commande au pont qui fait un dump via le driver (même logique que `arc_dump`) et enregistre le fichier côté serveur (chemin configurable dans le bridge).

Le plugin Lua utilise des appels socket pour communiquer avec `arc_ce_bridge.py`, qui parle à `/dev/arc_mem`. Ainsi, CE utilise bien la lecture/écriture “kernel” via ton driver.

---

## 4. Résumé

| Objectif | Méthode |
|--------|--------|
| **Driver actif (kernel mode)** | `sudo insmod arc_mem_stealth.ko` |
| **Dump Arc Raiders** | `sudo ./kernel/arc_dump <PID> ~/arc_raiders_dump.bin` |
| **Analyse du dump** | `arc_dump_read.py`, `find_offsets_reverse.py`, etc. |
| **CE + driver** | Lancer `arc_ce_bridge.py`, puis utiliser `arc_ce_plugin.lua` dans CE pour set PID, read/write et dump via le pont. |

En pratique : pour seulement dumper Arc Raiders en “kernel mode”, charger le driver et utiliser `arc_dump` suffit. Le pont + plugin CE sont utiles si tu veux garder l’interface CE (recherche, listes, etc.) tout en passant par ton driver.
