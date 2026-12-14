# Guide — Projet 3 : Incident Triage (A2A)

## 1. Le projet en une phrase

Les agents des Projets 1 et 2 deviennent des **services indépendants** qui se décrivent par
une **Agent Card**. Un troisième agent, l'**orchestrateur**, les découvre par le réseau, leur
délègue le travail et fusionne leurs réponses en **une fiche d'incident**.

## 2. Le concept : A2A (Agent-to-Agent)

| | MCP (Projet 2) | A2A (Projet 3) |
|---|---|---|
| Relie | un agent ↔ des **outils / données** | un agent ↔ d'**autres agents** |
| L'autre côté est | une fonction déterministe | un agent autonome, avec son propre LLM et ses outils |
| Découverte | `tools/list` | une **Agent Card** JSON à `/.well-known/agent-card.json` |
| On envoie | un appel d'outil avec arguments | une **tâche** en langage naturel |

L'idée clé : l'orchestrateur **n'importe pas le code** des autres agents. Il ne connaît
qu'une URL. Les agents pourraient tourner sur d'autres machines, dans d'autres langages
ou d'autres frameworks.

```
                       ┌──────────────────────────┐
   toi (adk web) ────▶ │  triage_orchestrator     │   client A2A
                       └──────┬─────────────┬─────┘
                     A2A      │             │      A2A
           ┌──────────────────▼───┐   ┌─────▼────────────────────┐
           │ diagnostics_agent    │   │ runbook_agent            │
           │ :8002 (Projet 2)     │   │ :8001 (Projet 1)         │
           └──────────┬───────────┘   └─────────┬────────────────┘
                 MCP  │ stdio                   │ recherche vectorielle
           ┌──────────▼───────────┐   ┌─────────▼────────────────┐
           │ alarm_server.py      │   │ ChromaDB (.chroma)       │
           └──────────────────────┘   └──────────────────────────┘
```

Remarque l'**empilement** : `diagnostics_agent` est un *serveur* A2A qui est lui-même un
*client* MCP. Les deux protocoles se complètent.

### L'Agent Card

C'est la « carte de visite » d'un agent, publiée à une adresse standard. Elle contient
son nom, sa description, son URL, et ses **skills** (compétences). Avec `to_a2a()`, ADK la
génère automatiquement : les outils de l'agent y apparaissent comme skills.

## 3. Le code, fichier par fichier

### 3.1 `_common.py` — configuration partagée

- Charge le **même `.env`** que `adk web` (clé API, modèle).
- Ajoute `project1_rag/v1-basics/` et `project2_mcp/` au `sys.path` ([L16-L18](_common.py#L16-L18)) :
  les services **réutilisent tels quels** les agents des projets précédents.
- Fixe les ports : `RUNBOOK_PORT = 8001`, `DIAGNOSTICS_PORT = 8002` ([L20-L21](_common.py#L20-L21)).

### 3.2 `runbook_service.py` — le Projet 1 devient un service A2A

```python
from runbook_agent.agent import root_agent        # l'agent du Projet 1, inchangé
app = to_a2a(root_agent, host="localhost", port=RUNBOOK_PORT)
uvicorn.run(app, ...)
```
- [`to_a2a()`](runbook_service.py#L17) enveloppe n'importe quel agent ADK dans une application web
  (ASGI) qui parle le protocole A2A et **génère l'Agent Card**.
- `uvicorn` est le serveur web qui fait tourner cette application.

### 3.3 `diagnostics_service.py` — le Projet 2 devient un service A2A **en lecture seule**

```python
diagnostics_agent = make_alarm_agent(read_only=True, name="diagnostics_agent")
app = to_a2a(diagnostics_agent, host="localhost", port=DIAGNOSTICS_PORT)
```
- [L19](diagnostics_service.py#L19) réutilise la fabrique du Projet 2 avec `read_only=True`
  → l'outil `acknowledge_alarm` n'est **pas du tout chargé**.
- **Sécurité par conception** : un agent appelé par un autre agent n'a aucun humain
  derrière pour confirmer. On ne lui donne donc pas le pouvoir de modifier la console.
  Tu peux le vérifier : `acknowledge_alarm` n'apparaît pas dans son Agent Card.

### 3.4 `agents/triage_orchestrator/agent.py` — l'orchestrateur (client A2A)

**Les agents distants — [L25-L35](agents/triage_orchestrator/agent.py#L25-L35)**
```python
diagnostics_agent = RemoteA2aAgent(
    name="diagnostics_agent",
    agent_card="http://localhost:8002/.well-known/agent-card.json",
)
```
`RemoteA2aAgent` lit l'Agent Card, puis envoie les tâches à l'URL qu'elle indique.
Les URL sont surchargeables par `RUNBOOK_AGENT_URL` / `DIAGNOSTICS_AGENT_URL`
([L22-L23](agents/triage_orchestrator/agent.py#L22-L23)) : tu peux pointer vers une autre machine.

**Les agents comme outils — [L60](agents/triage_orchestrator/agent.py#L60)**
```python
tools=[AgentTool(agent=diagnostics_agent), AgentTool(agent=runbook_agent)]
```
`AgentTool` transforme un agent en **outil** appelable. Différence importante avec les
*sub-agents* d'ADK :
- avec `AgentTool`, l'orchestrateur **garde la main** : il appelle, reçoit la réponse, puis enchaîne ;
- avec un sub-agent, la conversation serait **transférée** à l'autre agent.

C'est ce qui permet la séquence voulue : diagnostics **puis** runbook **puis** synthèse.

**L'instruction** impose :
1. appeler `diagnostics_agent` **en premier** (situation en direct + preuves) ;
2. appeler `runbook_agent` avec le **problème diagnostiqué** (pas la question brute) ;
3. fusionner en une fiche : *Impact / Root cause / Action plan [RB-xxx] / Similar past incidents / Escalation* ;
4. s'il y a plusieurs incidents, les **prioriser** par sévérité et impact.

L'orchestrateur n'a **aucun outil ni donnée** à lui : il ne fait que coordonner.

## 4. Comment le tester

Prérequis : la base RAG doit exister (`python project1_rag/v1-basics/ingest.py`, voir le guide du Projet 1).

Il faut **3 terminaux**, chacun ouvert à la racine du repo avec le venv activé :

```powershell
.venv\Scripts\Activate.ps1
```

### Étape 1 — Terminal 1 : le service runbook

```powershell
python project3_a2a/runbook_service.py
```
✅ Attendu : `Uvicorn running on http://localhost:8001`

### Étape 2 — Terminal 2 : le service diagnostics

```powershell
python project3_a2a/diagnostics_service.py
```
✅ Attendu : `Uvicorn running on http://localhost:8002`

### Étape 3 — Vérifier les Agent Cards

Ouvre dans le navigateur :
- http://localhost:8001/.well-known/agent-card.json → `runbook_agent`, skills : `search_runbooks`, `search_past_incidents`
- http://localhost:8002/.well-known/agent-card.json → `diagnostics_agent`, skills : `list_active_alarms`, `get_device`, `get_interface_stats`, `get_alarm_history`
  (et **pas** `acknowledge_alarm` : il est en lecture seule)

Ou en PowerShell :
```powershell
Invoke-RestMethod http://localhost:8002/.well-known/agent-card.json | Select-Object name, description
```

### Étape 4 — Terminal 3 : l'orchestrateur

```powershell
adk web project3_a2a/agents
```

Ouvre http://localhost:8000 et choisis **triage_orchestrator**.

| Question | Ce que tu dois observer |
|---|---|
| `Give me an incident brief for MTL-CORE-01` | 2 appels : `diagnostics_agent` puis `runbook_agent`. Fiche avec le lien Te0/0/1 dégradé (CRC, 7 flaps, RX −16.8 dBm), plan d'action [RB-002]/[RB-003], incident similaire INC-24017 |
| `LAV-ACC-07 is down, do I need to dispatch someone?` | L'orchestrateur doit répondre **non** : l'amont LAV-DIST-02 est en maintenance (cf. runbook tempête d'alarmes / maintenance) |
| `What's going on in the network right now? Prioritise.` | Plusieurs fiches courtes, classées par sévérité/impact (MTL-CORE-01 et LAV-ACC-07 en tête) |

Pendant ce temps, **regarde les terminaux 1 et 2** : tu vois arriver les requêtes A2A
venant de l'orchestrateur. C'est la preuve que les agents communiquent par le réseau.

Dans `adk web`, l'onglet **Events** montre le texte exact que l'orchestrateur a envoyé à
chaque agent distant, et ce qu'il a reçu.

### Étape 5 — Test de résilience (optionnel)

Arrête le terminal 2 (`Ctrl+C`) puis repose une question : l'orchestrateur ne peut plus
joindre `diagnostics_agent` (*connection refused*). Relance le service et la question
fonctionne de nouveau, sans redémarrer l'orchestrateur.

### Arrêter

`Ctrl+C` dans chacun des 3 terminaux.

## 5. Coût et limites du free tier

Une question à l'orchestrateur coûte **plusieurs appels au modèle** : environ 3 pour
l'orchestrateur, plus ceux de chaque agent distant (qui utilisent leurs propres outils).
C'est le projet qui touche le plus vite la limite `429 RESOURCE_EXHAUSTED` :
espace tes questions d'une minute si besoin.

## 6. Problèmes fréquents

| Symptôme | Cause / solution |
|---|---|
| `Connection refused` sur 8001/8002 | Les terminaux 1 et 2 ne sont pas lancés (ou ont planté : regarde leur sortie) |
| `address already in use` sur 8001/8002 | Un ancien service tourne encore. Trouve-le avec `Get-NetTCPConnection -LocalPort 8001` |
| Le service runbook plante : `Knowledge base not found` | Lance `python project1_rag/v1-basics/ingest.py` |
| Le service runbook plante : `DLL load failed ... cygrpc` | Smart App Control : `python -m pip install grpcio==1.71.0` |
| `ModuleNotFoundError: _common` | Lance les scripts **depuis la racine** du repo, comme indiqué |
| `429 RESOURCE_EXHAUSTED` | Limite du free tier, voir section 5 |

## 7. Pour aller plus loin

1. **Un troisième agent A2A** : un `comms_agent` (port 8003) qui rédige la note ServiceNow
   ou le message client à partir de la fiche. Crée `comms_service.py` sur le modèle de
   `runbook_service.py`, ajoute un `RemoteA2aAgent` + `AgentTool` dans l'orchestrateur,
   et une étape 4 dans son instruction.
2. **Agents sur une autre machine** : lance `diagnostics_service.py` ailleurs avec
   `host="0.0.0.0"`, puis définis `DIAGNOSTICS_AGENT_URL=http://<ip>:8002` dans `.env`.
3. **Compare avec les sub-agents** : remplace `tools=[AgentTool(...)]` par
   `sub_agents=[diagnostics_agent, runbook_agent]` et observe la différence : le contrôle
   est transféré au lieu d'être conservé, et la synthèse finale disparaît.
