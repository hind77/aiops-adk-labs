# Guide — Projet 2 : Alarm Console (MCP)

## 1. Le projet en une phrase

Une console d'alarmes réseau simulée (SQLite) est exposée comme **serveur MCP**, et un agent
ADK l'utilise pour diagnostiquer les pannes : lire les alarmes, remonter la topologie,
vérifier les interfaces, et **acquitter une alarme seulement avec ton accord**.

## 2. Le concept : MCP (Model Context Protocol)

MCP est un **protocole standard** entre une application IA (le *client*) et un système
qui fournit des outils ou des données (le *serveur*). On écrit le serveur **une seule fois**
et n'importe quel client MCP peut l'utiliser : ADK, Claude Desktop, VS Code, MCP Inspector…

```
┌────────────────────────┐        MCP (JSON-RPC)       ┌─────────────────────────┐
│  Client MCP            │  ── initialize ──────────▶  │  Serveur MCP            │
│  (agent ADK, Claude    │  ── tools/list ──────────▶  │  alarm_server.py        │
│   Desktop, test_client)│  ── tools/call ──────────▶  │      │                  │
│                        │  ◀─ résultat JSON ────────  │      ▼                  │
└────────────────────────┘                             │  SQLite noc.db          │
                                                       └─────────────────────────┘
```

Un serveur MCP offre **trois primitives** :

| Primitive | Qui la déclenche | Dans ce projet |
|---|---|---|
| **Tool** (outil) | Le **modèle** décide de l'appeler | `list_active_alarms`, `get_device`, `get_interface_stats`, `get_alarm_history`, `acknowledge_alarm` |
| **Resource** (ressource) | L'**application** la charge comme contexte | `noc://topology` |
| **Prompt** (modèle de prompt) | L'**utilisateur** le choisit | `triage_alarm` |

Et deux **transports** :
- **stdio** : le client lance le serveur comme sous-processus et lui parle par stdin/stdout (mode par défaut ici) ;
- **streamable HTTP** : le serveur écoute sur `http://localhost:8765/mcp` (option `--http`), utile pour un client distant.

## 3. Les données

`data/noc_seed.json` contient 9 équipements, 7 alarmes et des statistiques d'interfaces.
Au démarrage, le serveur les copie dans `project2_mcp/noc.db` (SQLite).

Les **scénarios** cachés dans les données :

| Scénario | Alarmes | Ce que l'agent doit comprendre |
|---|---|---|
| **MTL-CORE-01** | 1003 BAD LINK (−15 min) → 1001 BFD DOWN (−14 min) → 1002 BGP DOWN (−13 min) | Une seule cause : le lien Te0/0/1 qui flappe (7 flaps, CRC élevés, RX −16.8 dBm) a entraîné BFD puis BGP |
| **LAV-ACC-07** | 1006 injoignable (CRITICAL) | Ce n'est pas LAV-ACC-07 le problème : son équipement amont **LAV-DIST-02 est en maintenance** |
| **TOR-ACC-12** | 1004 CPU 96 % (SNMP ENGINE) | Cas classique de CPU élevé |
| **QC-DIST-03** | 1005 alimentation 2 HS | Redondance encore OK (PSU 1 fonctionne) |
| **MTL-ACC-21** | 1007 (déjà *cleared*) | N'apparaît pas dans les alarmes actives, seulement dans l'historique |

## 4. Le code, fichier par fichier

### 4.1 `alarm_server.py` — le serveur MCP

**La base de données — [`seed_db()`](alarm_server.py#L44)**
- Crée 3 tables : `devices`, `alarms`, `interfaces`.
- Les dates d'alarme sont calculées à partir de `minutes_ago` → la démo paraît toujours « en direct ».
- `CREATE TABLE IF NOT EXISTS` + `INSERT OR IGNORE` : l'opération est **idempotente**.
  C'est nécessaire car ADK peut lancer **deux** processus serveur en même temps
  (un par `McpToolset`, voir plus bas).
- `--reset` supprime `noc.db` et la recrée : utile après avoir acquitté des alarmes.

**Le serveur — [`MCPServer(...)`](alarm_server.py#L95)**
`instructions` est un texte que le serveur envoie au client pendant le handshake pour
expliquer comment s'en servir.

**Les outils de lecture**
Chaque outil est une fonction Python décorée par `@mcp.tool(...)`. Comme dans ADK,
la **signature** et la **docstring** deviennent le schéma de l'outil vu par le modèle.

| Outil | Ligne | Rôle |
|---|---|---|
| `list_active_alarms(severity, site)` | [L105](alarm_server.py#L105) | Alarmes non *cleared*, filtrables, avec `device_in_maintenance` |
| `get_device(name)` | [L132](alarm_server.py#L132) | Détails + **remontée de la chaîne amont** (`upstream_path`), équipements en aval, alarmes actives |
| `get_interface_stats(device)` | [L168](alarm_server.py#L168) | Statut, flaps sur 10 min, erreurs CRC, puissance optique RX |
| `get_alarm_history(device)` | [L179](alarm_server.py#L179) | Toutes les alarmes, y compris *cleared* |

Le cœur « intelligent » est la boucle de [`get_device()`](alarm_server.py#L146-L158) :
elle remonte d'équipement en équipement vers l'amont et note pour chacun s'il est en
maintenance ou en alarme. C'est l'**isolation de panne** que fait un vrai NMS :
si l'amont est tombé, l'aval n'est qu'une victime.

**Les annotations d'outils**
- `READ_ONLY = ToolAnnotations(read_only_hint=True, ...)` ([L32](alarm_server.py#L32)) :
  le serveur **déclare** aux clients que ces outils ne modifient rien.
- `acknowledge_alarm` ([L191](alarm_server.py#L191)) a `read_only_hint=False` : c'est le seul outil d'écriture.
  Il passe une alarme de `active` à `acknowledged` avec une note.
  ⚠️ Une annotation est une **indication**, pas une protection : la vraie protection est côté client (voir 4.2).

**La resource — [`noc://topology`](alarm_server.py#L210)**
Un texte qui décrit qui est en amont de qui, avec `[MAINTENANCE]`. Un client peut le charger
tel quel comme contexte, sans que le modèle ait à « appeler » quoi que ce soit.

**Le prompt — [`triage_alarm(alarm_id)`](alarm_server.py#L219)**
Un modèle de consigne réutilisable : « fais le triage de l'alarme X en 4 étapes ».
Dans Claude Desktop, il apparaît comme une commande que l'utilisateur peut choisir.

**Point d'entrée — [L231](alarm_server.py#L231)**
- par défaut : `mcp.run()` → transport **stdio** ;
- `--http` → **streamable HTTP** sur le port 8765 ;
- `--reset` seul → réinitialise la base et quitte.

### 4.2 `alarm_console_agent/agent.py` — l'agent ADK (client MCP)

L'agent ne contient **aucun code d'alarme** : il découvre les outils via MCP.

**La connexion — [`_connection()`](alarm_console_agent/agent.py#L30)**
`StdioConnectionParams` dit à ADK : « lance `python alarm_server.py` en sous-processus et
parle-lui en stdio ». `sys.executable` garantit qu'on utilise le Python du venv.

**Deux toolsets séparés — [`make_alarm_agent()`](alarm_console_agent/agent.py#L40)**
```python
tools = [McpToolset(..., tool_filter=READ_TOOLS)]          # 4 outils de lecture
if not read_only:
    tools.append(McpToolset(..., tool_filter=WRITE_TOOLS,  # acknowledge_alarm
                            require_confirmation=True))    # ← human-in-the-loop
```
- `tool_filter` choisit quels outils du serveur sont exposés au modèle.
- `require_confirmation=True` ([L48](alarm_console_agent/agent.py#L48)) : avant d'exécuter
  `acknowledge_alarm`, ADK **met l'agent en pause et te demande de confirmer**.
  C'est une garantie côté client, indépendante de ce que le modèle « veut » faire.
- Le paramètre `read_only=True` retire complètement l'outil d'écriture.
  Le Projet 3 réutilise cette fonction de cette façon.

**L'instruction** impose la méthode de diagnostic : vue d'ensemble → `get_device` et
chaîne amont → statistiques d'interface → corrélation temporelle des alarmes.
Format : *Situation / Evidence / Likely root cause / Recommended next action*.
Une question hors sujet (la météo…) reçoit une seule phrase « hors de mon périmètre »,
sans le template et sans appel d'outil.

### 4.3 `test_client.py` — un client MCP « à la main », sans LLM

Ce script montre ce qui se passe **sous** l'agent :
1. il lance le serveur en sous-processus (stdio) ;
2. `session.initialize()` = le **handshake** MCP ;
3. `list_tools()`, `list_resources()`, `list_prompts()` = la **découverte** ;
4. `call_tool(...)` et `read_resource(...)` = exactement ce que fait un agent, mais
   ici c'est toi qui choisis les appels, pas le modèle.

### 4.4 `claude_desktop_config.example.json`

Exemple de configuration pour brancher **le même serveur** sur Claude Desktop :
c'est la démonstration que MCP est réutilisable d'un client à l'autre.

## 5. Comment le tester

Depuis la racine du repo, venv activé :

```powershell
.venv\Scripts\Activate.ps1
```

### Étape 1 — Le protocole brut (pas de clé API, pas de LLM)

```powershell
python project2_mcp/test_client.py
```

✅ Attendu :
```
TOOLS: ['list_active_alarms', 'get_device', 'get_interface_stats', 'get_alarm_history', 'acknowledge_alarm']
RESOURCES: ['noc://topology']
PROMPTS: ['triage_alarm']
```
puis les 2 alarmes CRITICAL (1006 et 1002), la fiche de LAV-ACC-07 avec
`LAV-DIST-02 … "maintenance": true`, et la topologie.

### Étape 1 bis — Voir la console d'alarmes (tableau de bord, sans LLM)

Avant de questionner l'agent, regarde l'état du réseau comme un opérateur NOC :

```powershell
python project2_mcp/dashboard.py
```

Ouvre http://localhost:8050 : alarmes (actives, acquittées, effacées), équipements et
topologie (badge `maintenance`), interfaces (flaps, CRC, RX en orange si anormal).
La page est **en lecture seule** et se rafraîchit toutes les 3 s : garde-la ouverte à côté
d'`adk web` pour voir l'alarme 1005 passer en `acknowledged` au moment où tu approuves.

### Étape 2 — L'agent

```powershell
adk web project2_mcp
```

Ouvre http://localhost:8000 et choisis **alarm_console_agent**.
(Si `adk.exe` est bloqué : `python -m google.adk.cli web project2_mcp`. Si le port 8000 est
pris : ajoute `--port 8080`.)

| Question | Ce que tu dois observer |
|---|---|
| `Show me all critical alarms` | Appel `list_active_alarms(severity="CRITICAL")` → alarmes 1006 et 1002 |
| `Why is LAV-ACC-07 down?` | `get_device` → l'agent conclut que **LAV-DIST-02 (amont) est en maintenance** ; il ne blâme pas LAV-ACC-07 |
| `Investigate MTL-CORE-01` | Chronologie **BAD LINK → BFD DOWN → BGP DOWN**, avec preuves : 7 flaps, CRC, RX −16.8 dBm sur Te0/0/1 |
| `Acknowledge alarm 1005 with note "RMA opened INC-24400"` | ⚠️ **Test human-in-the-loop** : ADK affiche une **demande de confirmation**. Refuse une fois (rien ne change), puis recommence et accepte |

Après avoir accepté l'acquittement, vérifie qu'il a bien été enregistré :
`Show me the alarm history for QC-DIST-03` → l'alarme 1005 est `acknowledged` avec ta note.

### Étape 3 — Remettre la démo à zéro

```powershell
python project2_mcp/alarm_server.py --reset
```

### Bonus A — Le transport HTTP

```powershell
python project2_mcp/alarm_server.py --http
```
Le serveur écoute sur `http://localhost:8765/mcp`. N'importe quel client MCP « streamable HTTP »
peut s'y connecter. `Ctrl+C` pour arrêter.

### Bonus B — Explorer le serveur avec MCP Inspector (nécessite Node.js)

```powershell
npx @modelcontextprotocol/inspector .venv\Scripts\python.exe project2_mcp/alarm_server.py
```
Une interface web s'ouvre : tu peux lister les tools, la resource et le prompt, et
appeler chaque outil à la main.

### Bonus C — Claude Desktop

Copie le contenu de `claude_desktop_config.example.json` dans la configuration MCP de
Claude Desktop en remplaçant les chemins, par exemple :
- `command` : `C:\\chemin\\vers\\aiops-adk-labs\\.venv\\Scripts\\python.exe`
- `args` : `["C:\\chemin\\vers\\aiops-adk-labs\\project2_mcp\\alarm_server.py"]`

(remplace `C:\\chemin\\vers\\aiops-adk-labs` par le dossier où tu as cloné le repo)

Redémarre Claude Desktop : les outils `noc-alarm-console` apparaissent.

## 6. Problèmes fréquents

| Symptôme | Cause / solution |
|---|---|
| `adk.exe` bloqué (« An Application Control policy has blocked this file ») | Smart App Control de Windows bloque le lanceur. Utilise `python -m google.adk.cli web project2_mcp` |
| `ModuleNotFoundError: mcp.server.mcpserver` | SDK MCP v1 installé. `pip install "mcp>=2,<3"` |
| L'agent ne voit aucun outil / timeout | Le serveur plante au démarrage : lance `python project2_mcp/alarm_server.py --reset` pour voir l'erreur |
| `adk web` : port 8000 déjà pris | Un autre `adk web` tourne : ajoute `--port 8080`, ou `Ctrl+C` dans l'autre terminal |
| `Alarm 1005 not found or not active` | Elle a déjà été acquittée : fais `--reset` |
| `404 NOT_FOUND ... model` / `429` | Voir le guide du Projet 1 (modèle dans `.env`, limite du free tier) |

## 7. Pour aller plus loin

1. **Nouvel outil de lecture** : `get_syslog(device)` qui renvoie de faux logs. Ajoute-le à
   `READ_TOOLS` dans l'agent, sinon le `tool_filter` le cache au modèle.
2. **Nouvel outil d'écriture** : `put_in_maintenance(device, change_id)`, ajouté à `WRITE_TOOLS`
   pour qu'il passe automatiquement par la confirmation.
3. **Nouveau scénario** : ajoute dans `noc_seed.json` une alarme sur `MTL-DIST-01` et observe
   si l'agent la relie à MTL-CORE-01 (son amont). Fais `--reset` après.
4. **Utilise la resource** : modifie l'agent pour qu'il lise `noc://topology` en début de
   conversation au lieu d'appeler `get_device` à chaque fois.

## 8. La suite : la v2 avec de vrais routeurs

La v1 a deux limites :
- les données sont figées : les alarmes sont écrites à la main ;
- la seule protection de l'écriture est côté client (`require_confirmation`).

La **v2** ([`v2-live-devices/`](v2-live-devices/GUIDE.md)) corrige les deux :
- 6 routeurs FRRouting tournent dans Docker ;
- les alarmes sont calculées sur l'état réel, et `chaos.py` provoque de vraies pannes ;
- l'agent peut réparer, avec des niveaux de risque, une approbation humaine et un journal
  d'audit **imposés par le serveur**.

Lis son [guide](v2-live-devices/GUIDE.md) avant de la lancer.
