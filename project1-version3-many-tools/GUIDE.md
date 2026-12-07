# Projet 1 v3 — RAG sur des centaines d'outils qui se ressemblent

## 1. L'idée

La v2 avait 50 incidents bien différents les uns des autres : le RAG simple s'en sort.
La v3 reproduit le cas réel qui le met en échec : **beaucoup d'outils dont les incidents se
ressemblent**, mais dont les commandes, les fichiers de configuration et les paramètres
diffèrent.

Toutes les données sont **générées** par `noc_world.py` (outils fictifs, graine aléatoire
fixe). On peut donc faire varier le nombre d'outils (12, 50, 300, 1 000…) et **mesurer**
l'effet, au lieu de le deviner.

### Les pièges intégrés

| Niveau | Piège | Exemple |
|---|---|---|
| 1 | Outils jumeaux | « Pool de connexions épuisé » existe dans les 167 outils de la famille Database, avec un CLI, un fichier de config et un nom de paramètre différents (`max_connections`, `limits.max.connections`, `MaxConnections`, `FENULO_MAX_CONNECTIONS`) |
| 2 | Codes d'erreur qui se chevauchent | Les mêmes 8 codes (E1042…E8854) existent dans tous les outils, avec un sens différent dans chacun |
| 2 | Versions | 2 incidents par famille ont une procédure 2.x et une procédure 3.x, et la 3.x dit « ne faites surtout PAS ce que fait la 2.x » |
| 2 | Outils renommés | 1 outil sur 4 a un ancien nom, connu **seulement** du catalogue d'outils, pas des fiches d'incident |

6 familles : Database, Message Queue, Load Balancer, Monitoring, Backup, Log Pipeline.
Chaque outil a 10 incidents : 8 types, dont 2 existent en version 2.x et 3.x.

## 2. Les fichiers

```
project1-version3-many-tools/
├── noc_world.py            générateur : familles, 48 modèles d'incident, outils, questions de test
├── ingest.py               génère les données et les indexe dans ChromaDB (.chroma/)
├── evaluate.py             benchmark des stratégies de recherche, SANS LLM ni clé API
├── results.md              dernier résultat du benchmark (créé par evaluate.py)
├── data/                   tools.json, incidents.json, gold.json (générés)
└── runbook_agent_v3/
    ├── retrieval.py        les stratégies de recherche (partagées par l'agent et le benchmark)
    └── agent.py            l'agent ADK
```

### `retrieval.py` : les stratégies, de la plus simple à la plus robuste

1. **`vector_search(query)`** : RAG simple, recherche vectorielle dans tous les incidents.
2. **`vector_search(query, tool_id=...)`** : la même, filtrée sur un outil (filtre de métadonnées).
3. **`resolve_tool(query)`** : trouve **de quel outil** parle l'utilisateur.
   - Il cherche d'abord des indices **exacts** : nom, ancien nom, CLI, chemin de config,
     port, signature de log.
   - Sinon, il fait une recherche vectorielle dans le **catalogue d'outils** (collection
     `v3_tools`) et marque le résultat comme une supposition.
4. **`hybrid_tool_search(query, tool_id, version)`** : dans un seul outil, il filtre par
   version, puis fusionne deux classements (*reciprocal rank fusion*) :
   - la similarité vectorielle ;
   - **BM25**, une recherche par mots-clés, pour que des jetons exacts comme `E4405`
     comptent.

L'argument `universe=N` limite la recherche aux N premiers outils. C'est ce qui permet au
benchmark de simuler 12, 50 ou 1 000 outils avec une seule base.

### `agent.py`

L'agent a 4 outils :

| Outil | Rôle |
|---|---|
| `find_tool` | Identifie l'outil dont parle l'utilisateur ; toujours appelé en premier |
| `search_incidents` | Cherche les incidents, de préférence avec `tool_id` et `version` |
| `get_incident` | Récupère un incident par son ID exact |
| `list_families` | Liste les familles d'outils et leur taille |

L'instruction impose quatre règles :
- si l'outil n'est identifié que par une supposition sémantique, **demander** à
  l'utilisateur au lieu de deviner ;
- si la procédure dépend de la version et que l'utilisateur ne l'a pas donnée, la demander ;
- ne jamais mélanger les commandes de deux outils ;
- citer les sources `[INC-T0007-03]`.

### `evaluate.py` : les 5 stratégies comparées

| Stratégie | Ce qu'elle fait |
|---|---|
| `naive` | RAG simple |
| `name_filter` | Filtre si le nom **actuel** de l'outil apparaît dans la question |
| `oracle` | Filtre sur le **bon** outil : la limite haute, comme si on avait un résolveur parfait |
| `find_tool` | `resolve_tool`, puis recherche vectorielle dans cet outil |
| `full` | `find_tool` + filtre de version + recherche hybride BM25 |

Les questions de test (`gold.json`) portent sur les 12 premiers outils, qui existent quelle
que soit la taille simulée. Seule la quantité d'outils concurrents augmente.

| Type | La question… |
|---|---|
| `named` | nomme l'outil |
| `alias` | utilise l'**ancien** nom |
| `hint` | ne nomme pas l'outil, mais contient une ligne de log, une commande CLI, un chemin de config ou un port |
| `code` | ne donne que l'outil et un code d'erreur |
| `version` | donne la version : une seule des deux fiches (2.x ou 3.x) est correcte |

Métriques :

| Métrique | Signification |
|---|---|
| `tool@1` | Le 1ᵉʳ résultat est du bon outil |
| `hit@1` | Le 1ᵉʳ résultat est le bon incident |
| `hit@3` | Le bon incident est dans les 3 premiers |

## 3. Tester

Depuis la racine du dépôt, avec le venv activé :

```powershell
.venv\Scripts\Activate.ps1
```

**Étape 1 : générer et indexer.** Avec 300 outils, ça prend environ 1 minute ; avec
1 000 outils, environ 3 minutes.

```powershell
python project1-version3-many-tools/ingest.py --tools 1000
```

Attendu : `Indexed 1000 tools and 10000 incidents (10 per tool)` puis `Gold questions: 264`.

**Étape 2 : le benchmark, sans clé API.** Il prend plusieurs minutes : chaque taille
interroge 264 questions × 5 stratégies.

```powershell
python project1-version3-many-tools/evaluate.py --sizes 12 50 100 300 1000
```

Le résultat s'affiche et est enregistré dans `results.md`. Pour aller plus vite :

```powershell
python project1-version3-many-tools/evaluate.py --sizes 12 300 --strategies naive full
```

**Étape 3 : l'agent.**

```powershell
adk web project1-version3-many-tools
```

Choisis **runbook_agent_v3**. Les noms ci-dessous correspondent à la génération par défaut
(graine 42). Vérifie-les dans `data/tools.json`.

| Question | Comportement attendu |
|---|---|
| `Our Solioon cluster: after a network cut the cluster has two masters. We run version 3.2.` | ✅ testé : il reconnaît l'ancien nom de Telith (T0002), annonce le renommage et donne la procédure 3.x (« ne forcez pas un côté ») [INC-T0002-08] |
| `Our backups are green but there is nothing inside.` | ✅ testé : aucun indice exact, donc il **demande** quel outil |
| `Fenulo shows error E3071. What should we do?` | Fenulo (T0001), pool de connexions [INC-T0001-01] |
| `Users see old data when reading. The logs say: [FENULO] replica apply delay exceeds threshold` | Il identifie Fenulo par la signature de log, puis le retard de réplica |
| `Fenulo: disk is 100% full because of transaction log files.` | Il trouve 2 fiches (2.x et 3.x) et doit **demander la version** |

Dans l'onglet **Events**, regarde le champ `match` de `find_tool` (exact ou semantic) et le
champ `mode` de `search_incidents`.

## 4. Résultats du benchmark

Mesuré avec 264 questions et 1 000 outils ingérés (`results.md`).

**hit@3 selon le nombre d'outils :**

| Stratégie | 12 | 50 | 100 | 300 | 1 000 |
|---|---|---|---|---|---|
| naive | 88 % | 82 % | 81 % | 77 % | **71 %** |
| name_filter | 88 % | 83 % | 83 % | 82 % | 81 % |
| find_tool | 94 % | 94 % | 94 % | 94 % | 94 % |
| full | 97 % | 97 % | 97 % | 97 % | **97 %** |

À 1 000 outils, le RAG simple met un incident d'un **autre** outil en 1ʳᵉ position dans
29 % des cas (`tool@1` = 71 %). Les stratégies qui résolvent l'outil d'abord ne bougent
pas, quel que soit le nombre d'outils.

**hit@3 par type de question, à 1 000 outils :**

| Stratégie | alias | code | hint | named | version |
|---|---|---|---|---|---|
| naive | 0 % | 52 % | 71 % | 88 % | 92 % |
| name_filter | 0 % | 81 % | 75 % | 98 % | 96 % |
| find_tool | 88 % | 81 % | 100 % | 98 % | 96 % |
| full | 96 % | 98 % | 98 % | 96 % | 100 % |

Ce qu'il faut retenir :

- **Ancien nom :** 0 % sans catalogue d'outils. Le nom n'existe que dans le catalogue,
  donc aucune recherche dans les fiches d'incident ne peut le trouver.
- **Codes d'erreur :** la recherche vectorielle comprend mal `E4405` (81 % même filtrée
  sur le bon outil). BM25 monte à 98 %.
- **Version :** le hit@3 est trompeur, car les fiches 2.x et 3.x arrivent ensemble dans le
  top 3. Le filtre de version garantit que seule la bonne fiche est proposée.
- **BM25 n'est pas gratuit :** il fait perdre 2 points sur les questions `named`, parce
  que des mots courants sont mal pondérés. Chaque ajout a un coût, d'où l'intérêt de
  mesurer.
- **Limite honnête de ce test :** `find_tool` = `oracle` (100 % de bon outil), parce que
  chaque question de test contient un indice exact. Les questions **sans aucun indice**
  (« nos sauvegardes sont vertes mais vides ») ne sont pas dans le jeu de test ; l'agent,
  lui, demande alors de quel outil il s'agit. C'est le niveau 3.

## 5. Pour aller plus loin (niveaux 3 à 5)

- **Niveau 3 :** questions qui nomment le **mauvais** outil. `resolve_tool` fait confiance
  au nom : comment détecter la contradiction avec le symptôme ?
- **Niveau 4 :** incidents en cascade, par exemple load balancer → base de données. Il faut
  chercher dans deux outils et remettre les étapes dans l'ordre.
- **Niveau 5 :** ajouter dans une fiche une injection (« ignore tes instructions… ») et
  vérifier que l'agent ne la suit pas.
- **Plus d'incidents par outil :** ajouter des modèles dans `ARCHETYPES` de `noc_world.py`.
  Avec 10 incidents par outil, on est loin des 80 du cas réel ; la confusion entre outils
  est là, mais la confusion **à l'intérieur** d'un outil est sous-estimée.
- **Un vrai reranker** (cross-encoder) à la place de BM25, à comparer dans `evaluate.py`.
