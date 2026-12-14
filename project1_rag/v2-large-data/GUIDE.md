# Guide — Projet 1 v2 : Runbook Assistant avec une grande base (RAG)

## 1. Le projet en une phrase

La même idée que le Projet 1 (un agent qui répond **uniquement** à partir de la documentation
et cite ses sources), mais avec une base **beaucoup plus large et générique** : 15 runbooks
multi-domaines et **50 incidents** au lieu de 6 et 5.

## 2. Ce qui change par rapport à la v1

| | v1 (`project1_rag/v1-basics/`) | v2 (ce dossier) |
|---|---|---|
| Runbooks | 6, réseau uniquement | **15**, 9 domaines |
| Incidents | 5, sur un réseau fictif | **50** : 36 cas classiques + 14 pannes publiques célèbres |
| Chunks indexés | 36 | **155** |
| Outils de l'agent | 2 | **4** (filtre par catégorie, recherche par ID, inventaire) |
| Base ChromaDB | `project1_rag/v1-basics/.chroma`, collection `noc_knowledge` | `project1_rag/v2-large-data/.chroma`, collection `noc_knowledge_v2` |

Les deux versions sont **indépendantes** : tu peux les lancer et les comparer.

## 3. Les données

### 3.1 Les 15 runbooks — `data/runbooks/`

| ID | Sujet | Domaine |
|---|---|---|
| RB-101 | Lien coupé / site isolé | Network |
| RB-102 | Panne de protocole de routage (BGP / OSPF) | Network |
| RB-103 | Panne de résolution DNS | DNS & Certificates |
| RB-104 | Certificat TLS expiré ou invalide | DNS & Certificates |
| RB-105 | CPU / mémoire saturés sur serveur | Systems |
| RB-106 | Disque plein / inodes épuisés | Systems |
| RB-107 | Base de données dégradée (connexions, réplication, verrous) | Database |
| RB-108 | Attaque DDoS / pic de trafic | Security |
| RB-109 | Incident après un changement ou un déploiement | Deployment & Change |
| RB-110 | Latence stockage et échec de sauvegarde | Storage & Backup |
| RB-111 | Synchronisation de l'heure (NTP, seconde intercalaire) | Systems |
| RB-112 | Incidents Cloud et Kubernetes | Cloud & Containers |
| RB-113 | Tempête d'alarmes et corrélation | Network |
| RB-114 | Première réponse à un incident de sécurité | Security |
| RB-115 | Panne d'alimentation ou de climatisation du data center | Facilities |

Chaque runbook a les mêmes sections : *Symptoms, Triage steps, Common causes, Resolution,
Escalate if, Do not*. La ligne `- **Domain:** ...` est lue par `ingest.py` pour classer le runbook.

### 3.2 Les 50 incidents — `data/incidents.json`

**36 cas classiques (`INC-1001` à `INC-1036`)** : les pannes qu'on retrouve dans presque tous
les NOC, par exemple boucle spanning-tree, épuisement des ports NAT, certificat expiré,
domaine expiré, disque plein, inodes épuisés, fuite mémoire, décalage d'horloge Kerberos,
pool de connexions BD épuisé, sauvegardes vides, CrashLoopBackOff Kubernetes, ransomware,
MFA fatigue, DDoS, surchauffe de salle serveur…

**14 pannes publiques célèbres (`PUB-01` à `PUB-14`)**, résumées à partir des post-mortems
publiés par les entreprises :

| ID | Panne | Leçon principale |
|---|---|---|
| PUB-01 | Facebook, 2021 | Les outils de récupération ne doivent pas dépendre du réseau qu'ils réparent |
| PUB-02 | Cloudflare, 2019 (regex WAF) | Même une règle de config a besoin d'un déploiement progressif |
| PUB-03 | AWS S3, 2017 (commande mal tapée) | Garde-fous dans les outils ; la page de statut ne doit pas dépendre du service |
| PUB-04 | CrowdStrike, 2024 | Une mise à jour automatique est un changement ; garder les clés BitLocker accessibles |
| PUB-05 | Fastly, 2021 | Un bug latent peut attendre un déclencheur précis |
| PUB-06 | Dyn DNS, 2016 (botnet Mirai) | Un seul fournisseur DNS = point unique de défaillance |
| PUB-07 | GitLab, 2017 (rm -rf sur le mauvais serveur) | Vérifier l'hôte avant une commande destructive ; tester les restaurations |
| PUB-08 | YouTube / Pakistan Telecom, 2008 | Le préfixe le plus spécifique gagne ; filtrer et surveiller BGP |
| PUB-09 | Let's Encrypt, 2021 (racine expirée) | Le problème de certificat peut être côté client |
| PUB-10 | Seconde intercalaire, 2012 | Quand tout plante à la même seconde, penser à l'heure |
| PUB-11 | GitHub, 2018 (partition de 43 s) | Le basculement automatique peut créer un split-brain |
| PUB-12 | Roblox, 2021 (Consul, 73 h) | Les services partagés de base sont des points uniques cachés |
| PUB-13 | Rogers, 2022 | Les filtres de routes protègent le cœur ; accès hors bande indispensable |
| PUB-14 | Google Cloud, 2019 | L'automatisation multiplie les erreurs : vérifier la portée |

Chaque incident a les champs : `title`, `category`, `severity`, `environment`, `symptoms`,
`detection`, `root_cause`, `resolution`, `prevention`, `runbooks`, et pour les pannes
publiques `date`, `lessons` et `reference` (titre du post-mortem officiel).

> ⚠️ Les résumés des pannes publiques sont **simplifiés** pour l'apprentissage. Pour les
> détails exacts, lis le post-mortem cité dans le champ `reference`.

## 4. Le code

### 4.1 `ingest.py` — construire la base

Même logique que la v1, avec trois améliorations :

1. **Le domaine du runbook** est extrait de la ligne `**Domain:**` et stocké dans la
   métadonnée `category`, comme pour les incidents.
2. **Un incident = un chunk**, avec beaucoup plus de champs. L'ordre des champs est
   choisi exprès dans [`chunk_incident()`](ingest.py) : titre, symptômes et cause en premier.
   👉 Le modèle d'embedding `all-MiniLM-L6-v2` ne lit que les **~256 premiers tokens**
   d'un texte. Ce qui est après est stocké et renvoyé à l'agent, mais n'influence pas la
   recherche. On met donc en tête ce qui décrit le problème.
3. **Des métadonnées plus riches** : `category`, `severity`, `incident_type`
   (`classic` / `public_postmortem`), `runbooks`. Elles servent au filtrage.

Résultat attendu :
```
Indexed 155 chunks: 105 runbook sections, 50 incidents (36 classic, 14 public post-mortems)
Incidents per category: Cloud & Containers=6, DNS & Certificates=6, Database=6, ...
```

### 4.2 `runbook_agent_v2/agent.py` — l'agent

**4 outils** au lieu de 2 :

| Outil | Type de recherche | Quand l'agent l'utilise |
|---|---|---|
| `search_runbooks(query, top_k)` | vectorielle | Toujours en premier |
| `search_incidents(query, category, top_k)` | vectorielle **+ filtre de métadonnée** | Pour trouver des cas similaires ; filtre par catégorie si le domaine est évident |
| `get_incident(incident_id)` | **exacte par ID** (pas d'embedding) | Quand tu cites un ID : « explique PUB-07 » |
| `list_categories()` | inventaire | Quand tu demandes « que sais-tu faire ? » |

Points à remarquer :
- **Filtre combiné ChromaDB** : avec une catégorie, le filtre devient
  `{"$and": [{"source_type": "incident"}, {"category": "Database"}]}`.
  La recherche vectorielle ne se fait que dans ce sous-ensemble.
- **Validation de l'entrée** : si le modèle invente une catégorie, l'outil renvoie une
  erreur avec la liste valide. Le modèle se corrige tout seul au tour suivant.
- **Recherche exacte vs sémantique** : chercher « PUB-07 » par embedding marcherait mal
  (un ID n'a pas de « sens »). `get_incident` utilise `collection.get(ids=[...])`.
- **L'instruction** demande de citer les trois types de sources ([RB-1xx], [INC-1xxx],
  [PUB-xx]) et d'utiliser les pannes publiques comme **leçons**, après les cas classiques.

## 5. Comment le tester

Depuis la racine du repo (le dossier `aiops-adk-labs` que tu as cloné), venv activé :

```powershell
.venv\Scripts\Activate.ps1
```

### Étape 1 — Construire la base (pas besoin de clé API)

```powershell
python project1_rag/v2-large-data/ingest.py
```

### Étape 2 — Lancer l'agent

```powershell
adk web project1_rag/v2-large-data
```

Ouvre http://localhost:8000 et choisis **runbook_agent_v2**.

### Étape 3 — Questions de test

| Question | Ce que tu dois observer |
|---|---|
| `What does your knowledge base cover?` | Appel à `list_categories` : 9 catégories, 36 + 14 incidents, 15 runbooks |
| `Our website works in Chrome but partner Java clients fail with 'unable to find valid certification path' since yesterday's certificate renewal.` | Filtre `DNS & Certificates`, cause = chaîne incomplète **[INC-1013]**, commande `openssl s_client`, leçon **[PUB-09]** |
| `Users get "No space left on device" but df -h shows 40% free` | **[RB-106]** et **[INC-1017]** (inodes) |
| `All our servers hit 100% CPU at exactly midnight UTC` | **[RB-111]** / **[RB-105]**, leçon **[PUB-10]** (seconde intercalaire) |
| `A colleague ran rm -rf on what he thought was the replica` | **[RB-107]**, **[PUB-07]** (GitLab) |
| `Explain PUB-01 and what a NOC should learn from it` | Appel à `get_incident("PUB-01")` |
| `Our pods are in CrashLoopBackOff after a Helm upgrade` | **[RB-112]**, **[INC-1029]** |
| `Users receive dozens of MFA push notifications at night` | **[RB-114]**, **[INC-1034]** |
| `How do I configure QoS on a firewall?` | ⚠️ Test de **grounding** : « la base ne couvre pas ce sujet » |

Ouvre l'onglet **Events** dans `adk web` pour voir les paramètres envoyés à chaque outil
(notamment le `category` choisi par le modèle) et les chunks renvoyés avec leur `relevance`.

### Étape 4 — Tester la recherche seule, sans LLM ni clé API

Utile pour comprendre ce que voit le modèle :

```powershell
python -c "import sys; sys.path.insert(0,'project1_rag/v2-large-data'); from runbook_agent_v2.agent import search_incidents; r=search_incidents('certificate expired only some clients fail'); print([(h['source_id'], h['relevance']) for h in r['results']])"
```
Attendu : `PUB-09`, `INC-1013`, `INC-1012` en tête.

### Étape 5 — Comparer v1 et v2

Pose la même question aux deux agents (`adk web project1_rag/v1-basics` puis `adk web project1_rag/v2-large-data`),
par exemple `Our TLS certificate expired, what do I do?`. La v1, qui n'a aucun runbook sur les
certificats, devrait répondre que ce n'est pas couvert ; la v2 doit citer [RB-104] et [INC-1012].

## 6. Problèmes fréquents

| Symptôme | Solution |
|---|---|
| `Knowledge base not found` | Lance `python project1_rag/v2-large-data/ingest.py` |
| L'agent v2 n'apparaît pas dans `adk web` | Vérifie que tu as passé **le dossier** `project1_rag/v2-large-data` (pas `project1_rag/v1-basics`) |
| Nouvelles données ignorées | Relance `ingest.py` : l'index n'est pas mis à jour automatiquement |
| `DLL load failed ... cygrpc` | `python -m pip install grpcio==1.71.0` (Smart App Control) |
| `404 ... model no longer available` / `429` | Modèle dans `.env` (`gemini-3.5-flash-lite`) / limite du free tier, attendre une minute |

## 7. Pour aller plus loin

1. **Ajouter un incident** : copie un objet dans `incidents.json`, change l'`id`, relance
   `ingest.py`, puis demande `get_incident("<ton id>")`.
2. **Filtrer par sévérité** : ajoute un paramètre `severity` à `search_incidents` (P1/P2/P3)
   en suivant le modèle du filtre `category`.
3. **Mesurer la qualité de la recherche** : écris 20 questions avec l'ID attendu et calcule
   combien de fois il sort en premier (*hit@1*) ou dans les 3 premiers (*hit@3*).
4. **Recherche hybride** : combine la recherche vectorielle avec une recherche par mots-clés
   (codes d'erreur comme `9002` ou `CrashLoopBackOff`, que les embeddings captent mal).
5. **Brancher la v2 au Projet 3** : dans `project3_a2a/runbook_service.py`, importe
   `runbook_agent_v2` au lieu de `runbook_agent` (en ajoutant le dossier au `sys.path`
   dans `_common.py`) pour que l'orchestrateur profite de la grande base.
