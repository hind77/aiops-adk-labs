# Guide — Projet 1 : Runbook Assistant (RAG)

## 1. Le projet en une phrase

Un agent qui répond aux questions d'un opérateur NOC **uniquement** à partir des runbooks
de l'équipe et de l'historique d'incidents, et qui **cite ses sources** ([RB-002], [INC-24017]).

## 2. Le concept : RAG (Retrieval-Augmented Generation)

Un LLM seul répond « de mémoire » : il peut inventer une commande ou une procédure.
Le RAG ajoute une étape avant la réponse :

```
Question de l'opérateur
        │
        ▼
 ┌──────────────┐   1. Retrieval : on cherche les passages
 │  Recherche   │      les plus proches de la question
 │  vectorielle │      dans une base (ChromaDB)
 └──────┬───────┘
        │ passages trouvés (runbooks + incidents)
        ▼
 ┌──────────────┐   2. Augmented Generation : le modèle
 │    Gemini    │      répond en s'appuyant SEULEMENT
 └──────┬───────┘      sur ces passages, avec citations
        ▼
   Réponse sourcée
```

Le projet se fait en **deux temps** :

| Étape | Fichier | Quand |
|---|---|---|
| Construire la base de connaissances | `ingest.py` | Une fois, puis à chaque modification de `data/` |
| Interroger la base via un agent | `runbook_agent/agent.py` | À chaque question |

### Qu'est-ce qu'un embedding ?

Un **embedding** transforme un texte en une liste de nombres (un vecteur, ici 384 nombres)
de sorte que deux textes **de sens proche** donnent des vecteurs **proches**.
« BGP neighbour went down » et « BGP peer down » ne partagent presque aucun mot,
mais leurs vecteurs sont voisins. C'est ce qui permet de chercher par le sens et non
par mots-clés.

Ici l'embedding est calculé par le modèle local `all-MiniLM-L6-v2` (≈ 80 Mo, sur ton CPU,
gratuit). Rien n'est envoyé à Google pour cette étape.

## 3. Les données

| Fichier | Contenu |
|---|---|
| `data/runbooks/RB-001…RB-006_*.md` | 6 procédures NOC (équipement injoignable, BGP down, interface qui flappe, CPU élevé, alimentation, tempête d'alarmes) |
| `data/past_incidents.json` | 5 tickets d'incidents passés (symptôme, cause, résolution, runbook associé) |

Toutes les données sont **synthétiques** : n'y mets jamais de vraies données client tant
que tu utilises une clé gratuite (Google peut utiliser les prompts du free tier).

## 4. Le code, fichier par fichier

### 4.1 `ingest.py` — construire la base

**Découpage des runbooks — [`chunk_runbook()`](ingest.py#L28)**
- Chaque runbook est découpé à chaque titre `## ` → un *chunk* par section
  (Symptoms, Triage steps, Do not, Closure…).
- Le bloc avant le premier `##` devient le chunk « Overview ».
- **Astuce importante :** chaque chunk commence par `Runbook: <titre>\nSection: <section>`.
  Sans ça, une section « Triage steps » isolée ne dirait plus de quel runbook elle vient,
  et la recherche comme la citation seraient moins bonnes.
- Chaque chunk a des **métadonnées** : `source_type="runbook"`, `source_id="RB-002"`,
  `section`, `file`. Elles servent à filtrer et à citer.

**Découpage des incidents — [`chunk_incidents()`](ingest.py#L64)**
- Un ticket = un chunk, mis en forme en texte (Symptom / Root cause / Resolution).
- Métadonnée `source_type="incident"`.

**Indexation — [`main()`](ingest.py#L91)**
- Ouvre une base ChromaDB **persistante** dans `project1_rag/v1-basics/.chroma/`.
- **Supprime et recrée** la collection `noc_knowledge` à chaque fois
  → l'index correspond toujours exactement aux fichiers.
- `metadata={"hnsw:space": "cosine"}` ([ligne 106](ingest.py#L106)) : la distance utilisée
  est la distance cosinus (standard pour comparer des embeddings de texte).
- `collection.add(...)` calcule les embeddings et les stocke.

Résultat attendu : `Indexed 36 chunks (31 runbook sections, 5 incidents)`.

### 4.2 `runbook_agent/agent.py` — l'agent

**Ouverture paresseuse de la base — [`_get_collection()`](runbook_agent/agent.py#L27)**
La base n'est ouverte qu'au premier appel d'outil. Ainsi l'import du module ne plante
jamais, et si `ingest.py` n'a pas été lancé, l'erreur est claire :
`Knowledge base not found`.

**Recherche — [`_search()`](runbook_agent/agent.py#L42)**
- `collection.query(query_texts=[query], n_results=top_k, where={"source_type": ...})`
  → ChromaDB calcule l'embedding de la question et renvoie les `top_k` chunks les plus proches.
- Le filtre `where` ([ligne 47](runbook_agent/agent.py#L47)) sépare runbooks et incidents.
- `relevance = 1 - distance` : un score de similarité, plus il est haut, plus c'est pertinent.
- `top_k` est borné entre 1 et 8 (le modèle ne peut pas demander 500 résultats).

**Les deux outils — [`search_runbooks()`](runbook_agent/agent.py#L62) et [`search_past_incidents()`](runbook_agent/agent.py#L76)**
Ce sont de **simples fonctions Python**. ADK lit leur **signature** (types des paramètres)
et leur **docstring** (description + `Args:`) et les transforme automatiquement en
définition d'outil pour Gemini. 👉 La docstring n'est pas un commentaire décoratif :
c'est ce que le modèle lit pour décider quand et comment appeler l'outil.

**L'agent — [`root_agent`](runbook_agent/agent.py#L89)**
- `model` : lu depuis `GEMINI_MODEL` dans `.env` (chez toi : `gemini-3.5-flash-lite`).
- `instruction` impose la méthode :
  1. toujours appeler `search_runbooks` d'abord ;
  2. appeler `search_past_incidents` si l'historique peut aider ;
  3. répondre **uniquement** à partir du texte récupéré, sinon dire que ce n'est pas couvert ;
  4. citer `[RB-xxx]` / `[INC-xxxxx]`.
- Elle impose aussi le format : *Likely cause / Next steps / Escalate if / Similar past incidents*.
- `adk web` trouve l'agent grâce à la variable nommée exactement `root_agent`
  et au fichier `__init__.py` qui importe `agent`.

## 5. Comment le tester

Toutes les commandes se lancent **depuis la racine du repo**, venv activé :

```powershell
.venv\Scripts\Activate.ps1
```

### Étape 1 — Construire la base (pas besoin de clé API)

```powershell
python project1_rag/v1-basics/ingest.py
```

✅ Attendu : `Indexed 36 chunks (31 runbook sections, 5 incidents) into ...\project1_rag/v1-basics\.chroma`

### Étape 2 — Discuter avec l'agent

```powershell
adk web project1_rag/v1-basics
```

Ouvre http://localhost:8000 et choisis **runbook_agent** en haut à gauche.

| Question | Ce que tu dois observer |
|---|---|
| `BGP peer down right after a BFD session down. What do I check?` | Appels à `search_runbooks` puis `search_past_incidents`. Réponse avec `show bgp summary`, `show bfd neighbors`, citations **[RB-002]**, incident similaire **INC-24017** (fibre sale) |
| `CPU at 96% on a Catalyst 9300, top process SNMP ENGINE` | Citation du runbook CPU élevé **[RB-004]** et de l'incident passé **INC-24102** (même équipement TOR-ACC-12, SNMP) |
| `We got 60 unreachable devices at once at one site, what's the procedure?` | Runbook tempête d'alarmes / maintenance **[RB-006]** et incident **INC-24188** (64 équipements injoignables à Laval) |
| `How do I configure QoS on a firewall?` | ⚠️ Test de **grounding** : l'agent doit dire que les runbooks **ne couvrent pas** ce sujet, sans inventer de commandes |

### Étape 3 — Regarder sous le capot

Dans `adk web`, ouvre l'onglet **Events** (ou clique sur un appel d'outil) :
- tu vois la **requête** que Gemini a envoyée à `search_runbooks` (souvent reformulée par rapport à ta question) ;
- tu vois les **chunks exacts** renvoyés, avec leur `relevance` ;
- tu peux vérifier que chaque phrase de la réponse vient bien d'un de ces chunks.

### Test sans navigateur (optionnel)

```powershell
adk run project1_rag/v1-basics/runbook_agent
```

Tape ta question dans le terminal, `exit` pour quitter.

## 6. Problèmes fréquents

| Symptôme | Cause / solution |
|---|---|
| `Knowledge base not found` | Lance `python project1_rag/v1-basics/ingest.py` d'abord |
| `DLL load failed while importing cygrpc: An Application Control policy has blocked this file` | Smart App Control de Windows bloque `grpcio` récent. Solution : `python -m pip install grpcio==1.71.0` |
| `404 NOT_FOUND ... model ... is no longer available` | Le modèle de `.env` n'est plus ouvert aux nouveaux comptes. Mets `GEMINI_MODEL=gemini-3.5-flash-lite` |
| `429 RESOURCE_EXHAUSTED` | Limite du free tier : attends une minute |
| `No module named 'opentelemetry.util.genai'` dans les logs | Sans effet (traçage optionnel d'ADK), ignore |
| L'agent ne connaît pas un runbook que tu viens d'ajouter | Relance `ingest.py` : la base n'est pas mise à jour automatiquement |

## 7. Pour aller plus loin

1. **Ajoute un runbook** : crée `data/runbooks/RB-007_<sujet>.md` avec un titre `# RB-007 — ...`
   et des sections `##`, relance `ingest.py`, pose une question dessus.
2. **Filtre par modèle d'équipement** : ajoute une métadonnée `applies_to` dans
   `chunk_runbook()` et un paramètre optionnel `device_model` à `search_runbooks()`
   qui ajoute ce critère au `where`.
3. **Mesure la qualité** : prépare 10 questions avec le runbook attendu, et vérifie
   que `search_runbooks` le renvoie en premier (c'est un test de *retrieval*, sans LLM).
4. **Joue sur le découpage** : découpe par paragraphe au lieu de par section `##`
   et compare la pertinence des résultats.
