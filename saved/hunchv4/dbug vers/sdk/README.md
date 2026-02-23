# arc_mem SDK

SDK utilisateur pour le driver kernel **arc_mem** (`/dev/arc_mem`). Permet de lire/écrire la mémoire d’un processus cible (mode kernel, sans ptrace) depuis du C/C++, Python ou tout outil qui peut utiliser la lib.

## Prérequis

- Module kernel chargé : `sudo insmod arc_mem_stealth.ko` (ou `arc_mem.ko`)
- Device présent : `ls /dev/arc_mem`
- Accès root (ou udev rule pour `arc_mem` en 0666)

---

## C / C++

### Build

```bash
cd sdk
make
# Produit: libarc_mem.a, libarc_mem.so, arc_mem.h
```

### Utilisation

**Compilation :**
```bash
# Lier la static lib
gcc -o mon_tool mon_tool.c -I. -L. -larc_mem

# Ou inclure les sources
gcc -o mon_tool mon_tool.c arc_mem.c -I.
```

**API :**

| Fonction | Description |
|----------|-------------|
| `arc_mem_open(path)` | Ouvre `/dev/arc_mem` (path = NULL → défaut) |
| `arc_mem_close(h)` | Ferme le handle |
| `arc_mem_set_pid(h, pid)` | Définit le processus cible |
| `arc_mem_read(h, addr, buf, len)` | Lit la mémoire (retourne nb octets lus ou -1) |
| `arc_mem_write(h, addr, buf, len)` | Écrit la mémoire (retourne 0 ou -1) |
| `arc_mem_unhide(h)` | Démasque le module (pour rmmod, non-stealth) |

**Exemple minimal :**

```c
#include "arc_mem.h"
#include <stdio.h>

int main(int argc, char **argv) {
    int pid = argc > 1 ? atoi(argv[1]) : 0;
    if (!pid) return 1;

    arc_mem_handle_t *h = arc_mem_open(NULL);
    if (!h) { perror("open"); return 1; }

    if (arc_mem_set_pid(h, pid) != 0) { perror("set_pid"); arc_mem_close(h); return 1; }

    unsigned char buf[8];
    ssize_t n = arc_mem_read(h, 0x140000000, buf, sizeof(buf));
    if (n > 0)
        printf("Read %zd bytes\n", n);

    arc_mem_close(h);
    return 0;
}
```

**Constantes :**

- `ARC_MEM_DEVICE` : `/dev/arc_mem`
- `ARC_MEM_MAX_RW` : 1 Mo (taille max d’un read/write)

---

## Python

Le client Python officiel est dans la racine du projet : **`arc_mem_client.py`**.

```bash
# Depuis la racine "dbug vers"
python3 -c "
from arc_mem_client import ArcMemClient
c = ArcMemClient()
c.set_target(12345)
data = c.read_memory(0x140000000, 64)
print(data)
c.close()
"
```

Pour un usage type SDK (même API que la doc), tu peux importer :

```python
import sys
sys.path.insert(0, "/chemin/vers/dbug vers")
from arc_mem_client import ArcMemClient
```

**Méthodes :** `ping()`, `set_target(pid)`, `read_memory(addr, size)`, `write_memory(addr, data)`, `close()`.

---

## Intégration avec d’autres outils

- **Cheat Engine** : utiliser le bridge TCP `arc_ce_bridge.py` (voir `CHEAT_ENGINE_KERNEL.md`) ou un plugin qui appelle la lib C ou le client Python.
- **Dump mémoire** : `kernel/arc_dump` utilise le device ; pour un dump depuis ton code, utilise `arc_mem_set_pid` puis boucle sur les régions (ex. `/proc/<pid>/maps`) et `arc_mem_read` par blocs (≤ `ARC_MEM_MAX_RW`).

---

## Fichiers du SDK

| Fichier      | Rôle |
|-------------|------|
| `arc_mem.h` | Header C (IOCTL, struct, déclarations) |
| `arc_mem.c` | Implémentation de la lib (open/read/write/set_pid) |
| `Makefile`  | Build `libarc_mem.a` et `libarc_mem.so` |
| `README.md` | Cette doc |
