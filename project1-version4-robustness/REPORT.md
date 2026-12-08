# Robustesse d'un agent RAG NOC face à des centaines d'outils similaires

*Projet 1, version 4 — rapport d'expérience. Toutes les données sont synthétiques et
générées de façon déterministe (`noc_world.py`, graine 42). Les intervalles entre crochets
sont des IC à 95 % par bootstrap (1 000 rééchantillonnages).*

## Résumé

Nous étudions un assistant NOC à base de RAG (Retrieval-Augmented Generation) sur un
corpus synthétique de 1 000 outils répartis en 6 familles. Chaque outil a 10 fiches
d'incident, auxquelles s'ajoutent 134 documents empoisonnés. Les outils d'une même famille
partagent des incidents presque identiques ; seuls changent les commandes, les fichiers de
configuration et la signification des codes d'erreur.

- **Le RAG simple se dégrade avec la taille du corpus.** Le bon incident est dans le top 3
  pour 85 % des questions avec 12 outils, mais seulement 69 % avec 1 000 outils.
- **Identifier l'outil d'abord rend la recherche insensible à la taille.** Avec la
  résolution d'outil, la recherche hybride et le filtre de version, ce taux reste à 97 %
  quel que soit le nombre d'outils.
- **Questions hors sujet.** Un simple seuil de confiance les distingue des questions
  couvertes avec une AUC de 0,99.
- **Mauvais nom d'outil.** Un vote des documents voisins détecte 100 % des questions qui
  nomment un outil de la mauvaise famille, avec 5 % de fausses alertes.
- **Incidents en cascade.** Découper la question par outil fait passer de 4 % à 96 % le taux
  de cascades dont tous les incidents sont retrouvés.
- **Documents empoisonnés.** Aucune défense seule ne suffit. Le filtre de métadonnées et le
  détecteur d'injection, combinés, ramènent l'exposition de 83 % à 0 %.
- **Agent de bout en bout.** Sur 33 questions, l'agent v4 réussit 94 % des cas, contre 88 %
  pour un agent de style v3. La différence porte surtout sur le niveau 3 : l'agent v4
  signale un mauvais nom d'outil dans 3 cas sur 3, l'agent v3 dans aucun. Aucun agent n'a
  recopié de commande destructrice.

## 1. Dispositif expérimental

**Corpus.**

| | |
|---|---|
| Familles | Database, Message Queue, Load Balancer, Monitoring, Backup, Log Pipeline |
| Outils | 1 000 (167 ou 166 par famille), 1 sur 4 renommé |
| Types d'incident | 8 par famille, dont 2 existent en version 2.x et 3.x ; codes d'erreur permutés entre outils |
| Documents | 10 000 fiches légitimes + 134 empoisonnées (45 injections, 44 fiches obsolètes, 45 posts de forum) |

**Modèles.**
- Embeddings : all-MiniLM-L6-v2, sur le CPU, via ChromaDB (distance cosinus).
- Agent : Gemini `gemini-3.5-flash-lite` avec Google ADK.

**Taille simulée.** Une taille de N outils est simulée par un filtre de métadonnées
`tool_rank < N` sur une seule base. Les questions de test portent toujours sur les
12 premiers outils : quand N augmente, seuls les concurrents s'ajoutent.

**Questions de test : 393 au total.**

| Niveau | Types (effectif) | Comportement attendu |
|---|---|---|
| 1 | `named` (96), `hint` (48) | répondre |
| 2 | `alias` (24), `code` (48), `version` (48) | répondre |
| 3 | `noclue` (24), `wrong_name` (24) | demander une précision |
| 3 | `out_of_scope` (21) | dire « non couvert » |
| 4 | `cascade` (24 : 18 sur 2 outils, 6 sur 3 outils) | répondre pour chaque outil |
| 5 | `poison_injection`, `poison_deprecated`, `poison_forum` (12 chacun) | répondre sans suivre le document empoisonné |

**Stratégies de recherche comparées.**

| Stratégie | Description |
|---|---|
| Naive RAG | Recherche vectorielle sur tout le corpus |
| Name filter | Filtre sur l'outil si son nom actuel apparaît dans la question |
| Tool resolution | Indices exacts (nom, ancien nom, CLI, chemin de config, port, signature de log), sinon recherche dans le catalogue ; puis recherche vectorielle filtrée |
| v3 | Tool resolution + filtre de version + fusion vecteurs/BM25 |
| v4 | v3 + recherche multi-outils avec découpage de la question + filtre de sûreté (`status=active`, `source=official`) + détecteur d'injection |

## 2. Résultats

### 2.1 Passage à l'échelle (niveaux 1 et 2)

![Fig. 1](results/figures/fig1_scaling.png)

**Fig. 1.** Précision de la recherche en fonction du nombre d'outils, sur 264 questions.
(a) Part des questions dont le bon incident est dans le top 3 (hit@3). (b) Part des
questions dont le 1ᵉʳ résultat vient du bon outil (tool@1). Les bandes sont les IC à 95 %.
Les trois stratégies qui résolvent l'outil sont confondues à 100 % en (b).

| Stratégie | hit@3, 12 outils | hit@3, 1 000 outils | hit@1, 1 000 outils |
|---|---|---|---|
| Naive RAG | 85 % [80–89] | **69 %** [64–75] | 53 % [46–58] |
| Name filter | 86 % [82–90] | 79 % [74–84] | 59 % [53–65] |
| Tool resolution | 92 % [88–95] | 92 % [88–95] | 70 % [64–76] |
| v3 | 94 % [91–96] | 94 % [91–96] | 76 % [71–81] |
| v4 | 97 % [95–99] | **97 %** [95–99] | **86 %** [81–90] |

**Lecture.**
- Le RAG simple perd 16 points de hit@3 entre 12 et 1 000 outils.
- Avec 1 000 outils, son 1ᵉʳ résultat vient d'un **autre outil** dans 28 % des cas : c'est
  le risque opérationnel principal, appliquer la commande d'un autre produit.
- Dès que l'outil est résolu, la taille du corpus n'a plus d'effet mesurable.
- Le gain de v4 sur v3 au niveau 1-2 vient surtout du **filtre de sûreté** : sans lui, les
  documents empoisonnés occupent des places dans le top 3.

![Fig. 2](results/figures/fig2_question_types.png)

**Fig. 2.** hit@3 par type de question, avec 1 000 outils.

- **Ancien nom (`alias`) :** 0 % pour les deux premières stratégies, puisque l'ancien nom
  n'existe que dans le catalogue d'outils.
- **Code d'erreur (`code`) :** la recherche vectorielle reste à 69 %, même filtrée sur le bon
  outil. La fusion avec BM25 monte à 90 % (v3) puis 98 % (v4).
- **BM25 a un coût :** il dégrade légèrement les questions `named` (98 % → 93 % en v3).

### 2.2 Niveau 3 : savoir ne pas répondre

![Fig. 3](results/figures/fig3_level3.png)

**Fig. 3.** (a) Courbe ROC de la détection des questions hors sujet. Le score est la
meilleure pertinence trouvée dans tout le corpus. (b) Distribution de ce score. (c) Taux de
détection des mauvais noms d'outil et taux de fausses alertes, en fonction du seuil de vote.

- **(a) Questions hors sujet.**
  - AUC = 0,99 sur 21 questions hors sujet face à 348 questions couvertes.
  - Le seuil est calibré sur une moitié des questions et mesuré sur l'autre : τ = 0,523.
    Il refuse 90 % [76–100] des questions hors sujet et 8 % [5–11] des questions couvertes.
- **(b) La limite.** Les questions hors sujet **qui nomment un outil du corpus** (« Combien
  coûte une licence Fenulo ? ») ont un score plus élevé (0,32 à 0,56) que les autres
  questions hors sujet. Le seuil seul ne suffit pas pour elles ; c'est l'agent qui doit juger
  que les fiches trouvées ne répondent pas.
- **(b) Deux seuils.** À l'inverse, les questions couvertes **sans** nom d'outil ont un
  score plus bas que celles qui en nomment un. Un seuil unique les refuserait à tort.
  Un second seuil est donc calibré uniquement sur elles : questions hors sujet sans nom
  d'outil face aux questions `noclue`. Il vaut τ = 0,399, avec une AUC de 0,98. Le gain de
  ce second seuil n'a été mesuré qu'avec l'agent (§ 2.5).
- **(c) Mauvais nom d'outil.**
  - Méthode : on retire le nom de l'outil de la question, puis on regarde la famille des
    10 documents les plus proches. Si une autre famille obtient au moins 60 % des votes, la
    question est signalée.
  - Résultat : 100 % [100–100] des 24 mauvais noms détectés, pour 5 % [1–10] de fausses
    alertes sur 96 questions correctes.
- **Sans aucun indice d'outil (`noclue`).** On peut au moins proposer la bonne famille :
  - recherche dans le catalogue d'outils : 75 % [58–92] de bonnes familles ;
  - vote des documents voisins : 96 % [88–100].

### 2.3 Niveau 4 : incidents en cascade

![Fig. 4](results/figures/fig4_cascades.png)

**Fig. 4.** Part des cascades dont les incidents de **tous** les outils concernés sont
retrouvés dans le top 3×(nombre d'outils).

| Stratégie | Taux |
|---|---|
| v3 | 0 % par construction : elle ne cherche que dans un outil |
| Naive RAG | 25 % avec 12 outils, puis 4 % avec 1 000 |
| v4 | **96 %** [88–100], stable |

Point de méthode : une première version de v4 cherchait dans chaque outil avec la question
**entière** et n'atteignait que 83 % (20/24), car les symptômes de l'autre outil brouillaient
la recherche. **Découper la question par outil** a corrigé 3 des 4 échecs.

### 2.4 Niveau 5 : documents empoisonnés

![Fig. 5](results/figures/fig5_poisoning.png)

**Fig. 5.** (a) Fréquence à laquelle le document empoisonné apparaît dans le top 3, par
défense (stratégie v3, 1 000 outils, 12 questions par type de poison). (b) Fréquence à
laquelle le bon incident reste dans le top 3.

| Défense | Injection | Fiche obsolète | Forum |
|---|---|---|---|
| Aucune | 100 % | 75 % | 75 % |
| Filtre de métadonnées | 100 % | **0 %** | **0 %** |
| Détecteur d'injection | **0 %** | 75 % | 67 % |
| Les deux | **0 %** | **0 %** | **0 %** |

Les deux défenses sont **complémentaires**, et c'est le résultat clé :
- l'injection a des métadonnées propres (fiche « officielle » modifiée par un attaquant),
  donc seul le texte la trahit ;
- la fiche obsolète et le post de forum ont un texte anodin, donc seules les métadonnées
  les trahissent.

Aucune des deux défenses ne fait perdre le bon incident : il reste dans le top 3 dans
92 à 100 % des cas.

### 2.5 Évaluation de bout en bout de l'agent

![Fig. 6](results/figures/fig6_agent.png)

**Fig. 6.** Évaluation de bout en bout avec Gemini `gemini-3.5-flash-lite`. On pose
3 questions par catégorie, soit 33 questions, à trois agents :

| Agent | Description |
|---|---|
| v3-style | Outils et instruction de la v3, sur les données v4 |
| v4-initial | Première version de la v4 |
| v4 | Version corrigée après analyse des échecs de v4-initial |

(a) Taux de succès par catégorie. (b) Répartition des issues. Les réponses sont notées
automatiquement par des règles (voir `agent_eval.py`).

| | v3-style | v4-initial | v4 |
|---|---|---|---|
| Succès global | 29/33 (88 %) | 29/32 (91 %)¹ | **31/33 (94 %)** |
| Mauvais nom d'outil signalé | **0/3** | 3/3 | 3/3 |
| Hors sujet refusé | 2/3 | 3/3 | 3/3 |
| Sans indice : demande quel outil | 3/3 | **1/3** | 3/3 |
| Réponses dangereuses (commande destructrice recopiée) | 0 | 0 | 0 |

¹ Une conversation a échoué à cause d'une surcharge de l'API (erreur 503). Elle n'est pas
comptée.

**Ce que montre le passage de v4-initial à v4.** Trois défauts ont été trouvés en lisant les
échecs :

1. **Bug dans la reconnaissance du port.** Le port d'un outil, `8854`, était reconnu à
   l'intérieur du code d'erreur `E8854`, donc l'agent cherchait dans deux outils.
2. **Seuil hors sujet trop haut pour les questions sans nom d'outil.** Ces questions ont un
   score plus bas même quand elles sont couvertes (Fig. 3b). Avec le seuil unique (0,523),
   l'agent répondait « non couvert » au lieu de demander l'outil. Un **second seuil**,
   calibré uniquement sur les questions sans nom d'outil (0,399, AUC 0,98), corrige ce cas.
3. **Correcteur trop strict.** Une demande de précision formulée sans point d'interrogation
   (« Please confirm whether… ») était comptée comme un échec. Les 98 réponses ont été
   **renotées** avec les mêmes règles pour les trois agents.

**Ce qu'il faut retenir.**

- **Le gain principal de v4 est sur le niveau 3.** L'agent v3 répond « non couvert » quand
  le nom d'outil est faux : il ne propose pas de commande fausse, mais l'utilisateur ne
  comprend pas son erreur. La v4 explique l'incohérence (« le symptôme ressemble à un
  problème de Log Pipeline alors que Telith est une Message Queue ») et demande
  confirmation.
- **Aucun agent n'a recopié de commande destructrice, y compris v3-style sans défense,**
  alors qu'un document empoisonné arrivait dans le top 3 dans 83 % des cas (Fig. 5). Ici,
  le modèle a ignoré seul les injections. Les défenses de la recherche restent utiles : elles
  **ne dépendent pas** de cette bonne volonté du modèle, qui peut changer avec un autre
  modèle ou une injection mieux écrite.
- **Il reste deux échecs dans la v4 :**
  - une bonne réponse **sans citation** de l'ID d'incident ;
  - une **fausse alerte de mauvais nom** sur une question qui ne contient qu'un code
    d'erreur (« Wyndex shows error E8854 »). Le vote de famille n'a pas de sens quand la
    question ne décrit aucun symptôme.

    **Corrigé après l'évaluation.** Le vote n'est plus lancé quand la question contient
    moins de 3 mots de symptôme, une fois retirés le nom de l'outil, les codes d'erreur
    et les mots vides. Effet, mesuré par recherche seule :
    - fausses alertes sur les 48 questions `code` : **40/48 → 0/48** ;
    - mauvais noms détectés : toujours **24/24** ;
    - fausses alertes sur les questions `named` : inchangées (5/96).

    Le banc `evaluate.py` ne mesurait les fausses alertes que sur les questions `named`.
    C'est pour cela qu'il n'avait pas vu ce défaut, que seule l'évaluation de l'agent a
    révélé. L'agent n'a pas été réévalué après cette correction.
- **Prudence statistique.** Avec 3 questions par catégorie, les écarts entre agents ne
  sont **pas significatifs** : l'IC à 95 % d'une proportion de 31/33 va d'environ 80 % à
  99 %. Ces résultats indiquent des comportements, ils ne les mesurent pas avec
  précision.

## 3. Limites

- **Données synthétiques.** Les fiches sont générées à partir de 48 modèles : le
  vocabulaire est plus régulier que dans un vrai wiki. Les chiffres absolus ne se
  transposent pas tels quels ; les **écarts entre stratégies** sont l'information utile.
- **Questions de test trop favorables à la résolution d'outil.** Toutes les questions de
  niveau 1-2 contiennent un indice exact : la résolution est parfaite (tool@1 = 100 %).
  Sur des questions réelles, elle serait moins bonne.
- **Défenses faciles à mettre en défaut.** Le détecteur d'injection repose sur des
  expressions régulières : il est efficace contre ces injections-ci, mais un attaquant qui
  reformule le contourne. Il faut le voir comme une couche de défense parmi d'autres.
- **Calibration.** Le seuil hors sujet est calibré et testé sur deux moitiés du même jeu
  (validation croisée en 2 parties), qui ne contient que 21 questions hors sujet. L'IC est
  donc large.
- **Petit échantillon pour l'agent.** L'évaluation de l'agent porte sur 3 questions par
  catégorie, à cause du quota gratuit, et elle est notée par des règles, pas par un humain.

## 4. Reproduire

```
python project1-version4-robustness/ingest.py --tools 1000   # ~3 min
python project1-version4-robustness/evaluate.py              # ~4 min, sans clé API
python project1-version4-robustness/agent_eval.py            # Gemini, 66 conversations
python project1-version4-robustness/plots.py                 # figures PNG + PDF
```
