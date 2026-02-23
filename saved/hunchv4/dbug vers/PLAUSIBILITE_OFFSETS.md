# Plausibilité des offsets trouvés (0xDB210F8, 0x128, 0x138, BASE 0x8940000)

## Est-ce fort plausible ?

**Oui, c’est assez plausible**, pour les raisons suivantes.

### 1. Nombre d’acteurs = 10

- Le script a **trié les candidats par nombre d’acteurs** et a retenu celui avec **10 acteurs**.
- En **menu** ou au **loading**, la liste d’acteurs est souvent vide ou très petite (0–2).
- **10 acteurs** correspond bien à une partie en cours (joueurs, bots, loot, coffres, etc.), donc à un **vrai UWorld / Level** au moment du dump.

Donc ce candidat est plus crédible que ceux à 0 ou 2 acteurs.

### 2. BASE = 0x8940000

- Sous **Proton/Wine**, l’exe et les DLL ne sont pas à l’adresse Windows classique `0x140000000`.
- Les bases détectées dans ton dump (`0xba0000`, `0x1850000`, `0x7300000`, **0x8940000**, `0x57e90000`) sont typiques de modules chargés par le loader Wine.
- **0x8940000** est une base cohérente pour un module (exe ou grosse DLL) dans ce contexte. Ce n’est pas une preuve à 100 %, mais c’est **compatible** avec un build Arc Raiders sous Proton.

### 3. Structure Unreal (Level 0x128, Cluster 0x138)

- **PERSISTENT_LEVEL_OFF = 0x128** et **LEVEL_ACTOR_CLUSTER_OFF = 0x138** sont dans des **plages courantes** pour Unreal (UWorld → ULevel → conteneur d’acteurs).
- Les anciens offsets du projet (0x130, 0x148) viennent d’un autre build ; un patch peut **décaler** ces champs (nouveaux membres, changement de layout). 0x128 / 0x138 sont donc **possibles** pour ta version du jeu.

### 4. Ce qui peut encore être faux

- **Build différent** : si le dump et le jeu actuel ne sont pas exactement la même version, les offsets peuvent avoir changé.
- **Mauvais module** : 0x8940000 pourrait être une autre DLL que l’exe principal ; dans ce cas **UWORLD_PTR_BASE_OFF** serait correct *pour ce module*, mais en live la **BASE** du processus peut être différente (autre module qui contient GWorld).
- **Faux positif** : une autre structure en mémoire pourrait, par hasard, ressembler à UWorld→Level→Cluster avec 10 “acteurs” (pointeurs alignés). Peu probable mais pas impossible.

**En résumé** : c’est **fort plausible** que ce soit les bons offsets pour le dump analysé ; la vraie vérification se fait **en live** avec le jeu lancé (voir ci‑dessous).

---

## Comment on trouve ces offsets ?

### Principe (résumé)

1. **GWorld** = variable globale (ou quasi) qui pointe vers **UWorld**.
2. Le code du jeu fait des accès du type :  
   `mov rax, [rip + déplacement]`  
   pour charger l’adresse de GWorld depuis la section **.data** de l’exe.
3. En scannant le **dump** (ou la mémoire live) on cherche ces instructions, on déduit **où** est stocké le pointeur (adresse = instruction + 7 + déplacement), puis on lit ce pointeur et on **suit la chaîne** :
   - UWorld → **PersistentLevel** (Level) à l’offset `PERSISTENT_LEVEL_OFF`
   - Level → **LevelActorContainer** (cluster) à l’offset `LEVEL_ACTOR_CLUSTER_OFF`
   - Cluster → **TArray** d’acteurs (ptr + count) à `LEVEL_ACTOR_CONTAINER_ACTORS_OFF` (et +8 pour le count)
4. Si la chaîne est **valide** (pointeurs plausibles, nombre d’acteurs raisonnable, ex. 0–10000), on considère que les offsets sont bons pour ce dump.

### Étapes concrètes (dans le script)

- **find_offsets_reverse.py** (sur un dump) :
  1. Détecte les **bases exe** (régions MZ) dans le dump.
  2. Cherche les **patterns** `mov reg, [rip+disp32]` (plusieurs variantes : rax, rcx, r8, etc.) dans le code de chaque base.
  3. Pour chaque hit, calcule l’**adresse du pointeur** (rip+7+disp32), lit le **pointeur** dans le dump.
  4. Déduit **UWorld** (1 indirection ou direct selon le build).
  5. **Teste plusieurs combinaisons** de `PERSISTENT_LEVEL_OFF` et `LEVEL_ACTOR_CLUSTER_OFF` (et TArray) ; garde celles pour lesquelles Level→Cluster→Actors donne un **count** cohérent.
  6. Trie les candidats par **nombre d’acteurs** et retient le meilleur (ex. 10 acteurs).
  7. Écrit **UWORLD_PTR_BASE_OFF** (décalage par rapport à la base du module), **BASE** (base du module dans le dump), **PERSISTENT_LEVEL_OFF**, **LEVEL_ACTOR_CLUSTER_OFF** dans **offsets.json**.

Détail complet : **REVERSE_OFFSETS.md** (méthode manuelle avec Ghidra/IDA si les scripts ne suffisent pas).

---

## Comment confirmer que ce sont les bons ?

### 1. Vérification en live : `offset_validator.py`

Avec le **jeu lancé en partie** et le **driver arc_mem** chargé :

```bash
cd "dbug vers"
python3 offset_validator.py
# ou avec le PID du jeu :
python3 offset_validator.py <pid>
```

Le script :

- Charge **BASE**, **UWORLD_PTR_BASE_OFF**, **PERSISTENT_LEVEL_OFF**, **LEVEL_ACTOR_CLUSTER_OFF**, etc. depuis **offsets.json**.
- Lit en **mémoire live** :
  - le pointeur GWorld à `BASE + UWORLD_PTR_BASE_OFF`,
  - puis UWorld, Level, Cluster, TArray d’acteurs.
- Vérifie que chaque pointeur est valide et que le **nombre d’acteurs** est raisonnable (0–50000).

Si tout est **[OK]** à la fin → les offsets sont **compatibles** avec le processus actuel. Si la base du module en live n’est pas 0x8940000, il faudra soit que **offset_validator** (ou le SDK) utilise la **vraie base** lue depuis `/proc/<pid>/maps`, soit que tu mettes à jour **BASE** dans **offsets.json** avec la base réelle du module qui contient GWorld.

### 2. Vérification “à la main”

- Lancer le jeu + mem_server (ou un script qui utilise le SDK avec arc_mem).
- Vérifier que l’**ESP** affiche bien des acteurs (positions, types) cohérents avec la partie.
- Si les positions ou les types sont incohérents, les offsets acteur (RootComponent, POS_OFF, type, etc.) ou la chaîne monde peuvent être à revoir (par ex. avec le sondage acteur ou un reverse ciblé).

### 3. Si le validateur échoue

- Vérifier que le **même binaire** (même build) que le dump est lancé.
- Vérifier la **BASE** : sous Proton, l’exe peut être à une autre adresse qu’au moment du dump. Tu peux regarder `/proc/<pid>/maps` pour la région correspondant à l’exe (PioneerGame) et mettre **BASE** à la première adresse de cette région.
- Relancer **find_offsets_live.py** (jeu en partie) pour recalculer **UWORLD_PTR_BASE_OFF** (et éventuellement Level/Cluster) sur le processus **vivant** ; ça donne des offsets valides pour la session en cours.

---

## En bref

- **Plausibilité** : oui, c’est fort plausible (10 acteurs, BASE et structure cohérentes avec un dump en jeu sous Proton).
- **Comment on trouve** : scan des `mov [rip+disp32]` dans le dump, suivi de la chaîne UWorld→Level→Cluster→Actors avec plusieurs Level/Cluster offsets, puis tri par nombre d’acteurs.
- **Comment confirmer** : lancer **offset_validator.py** avec le jeu en partie et le driver ; si tout est [OK], utiliser ces offsets pour l’ESP ; sinon ajuster BASE ou refaire les offsets en live avec **find_offsets_live.py**.
