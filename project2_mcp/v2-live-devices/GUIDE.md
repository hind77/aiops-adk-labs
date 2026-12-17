# Guide — Projet 2 · v2 : Live devices (MCP sur de vrais routeurs)

> À lire avant de lancer. La v1 ([`../GUIDE.md`](../GUIDE.md)) doit être comprise d'abord :
> la v2 garde la même idée (un serveur MCP + un agent ADK) mais remplace la fausse base
> SQLite par **6 vrais routeurs** qui tournent dans Docker.

## 1. Le projet en une phrase

Un mini-réseau d'opérateur (6 routeurs FRRouting, OSPF + BGP) tourne dans Docker. Un serveur
MCP le surveille comme un vrai NMS, un script **casse** des choses pour de vrai, et un agent
ADK **diagnostique puis répare**, avec des règles de risque qu'il ne peut pas contourner.

## 2. Ce qui change par rapport à la v1

| | v1 — Alarm Console | v2 — Live devices |
|---|---|---|
| Les données | `noc_seed.json` → SQLite, figées | lues **en direct** sur les routeurs (`vtysh`, `ping`, `tc`) |
| Les alarmes | écrites à la main dans le JSON | **calculées** : état réel comparé à l'inventaire |
| Les pannes | scénarios inventés | **vraies pannes** injectées par `chaos.py` |
| L'écriture | `acknowledge_alarm` (une ligne en base) | **vrais changements** de config sur les routeurs |
| La protection | `require_confirmation` côté client ADK | **niveaux de risque côté serveur** + approbation humaine + audit |
| Le tableau de bord | lecture de `noc.db` (port 8050) | état réel + demandes de changement (port 8051) |

## 3. Les concepts

### 3.1 FRRouting dans Docker

**FRRouting (FRR)** est un logiciel de routage open source (OSPF, BGP, IS-IS…) utilisé en
production chez des opérateurs et dans les data centers. Sa console `vtysh` ressemble
beaucoup à Cisco IOS : `show ip ospf neighbor`, `configure terminal`, `interface eth1`,
`shutdown`…

Chaque routeur est un **conteneur Docker** (image `quay.io/frrouting/frr:10.7.1`, ~300 Mo,
téléchargée une fois). Chaque lien entre deux routeurs est un **réseau Docker** séparé en
`/29`. On parle à un routeur avec `docker exec <ROUTEUR> vtysh -c "<commande>"`, et c'est
exactement ce que fait le serveur MCP.

### 3.2 OSPF et BGP, juste ce qu'il faut

- **OSPF** (dans le réseau interne) : les routeurs voisins s'envoient des *hello* toutes les
  10 s. Si un voisin ne répond plus pendant **40 s** (*dead interval*), l'adjacence tombe et
  les routes sont recalculées. Une adjacence saine est en état **`Full`**. Les deux voisins
  doivent avoir le **même** hello interval, sinon ils s'ignorent : c'est le scénario
  `ospf-mismatch`.
- **BGP** (vers l'extérieur) : `MTL-CORE-01` (AS 65000) échange des routes avec le
  fournisseur `ISP-TRANSIT` (AS 64500). Une session saine est **`Established`**.

C'est pour ça que beaucoup d'alarmes apparaissent **~40 s** après une panne : c'est le temps
qu'OSPF met à déclarer un voisin mort. Ce n'est pas un bug, c'est le protocole.

### 3.3 Comment un NMS fabrique des alarmes

Un vrai NMS ne « reçoit » pas des alarmes toutes faites : il **compare** ce qui devrait
exister (l'inventaire, le CMDB) avec ce qui existe réellement.

```
inventory.py  (ce qui DEVRAIT être)         routeurs live (ce qui EST)
  MTL-CORE-01 ↔ LAV-DIST-02 en OSPF   ──▶   show ip ospf neighbor → absent
                                       ══▶  alarme OSPF NEIGHBOR DOWN
```

Puis il fait de la **corrélation** (isolation de panne) : quand 5 alarmes ont une seule
cause, il marque les 4 autres comme *symptômes* avec `probable_root_cause`. C'est ce qui
permet à l'agent de dire « c'est l'interface eth1 de LAV-DIST-02 » au lieu de lister
5 problèmes.

### 3.4 Gestion des changements (change management)

Dans un vrai NOC, personne ne tape une commande sur un routeur de production sans
**ticket de changement** : qu'est-ce qu'on change, pourquoi, quel risque, comment on
revient en arrière, qui a approuvé. L'étape 4 reproduit ça pour l'agent :

| Notion | Dans le projet |
|---|---|
| **Dry-run** | `plan_change` montre les commandes exactes sans rien toucher |
| **Niveau de risque** | calculé **par le serveur** (jamais par le LLM) : 1 = automatique, 2 = humain |
| **Blast radius** | les équipements qui perdent la connectivité si le changement tourne mal |
| **Approbation** | bouton du tableau de bord ou CLI ; **aucun outil MCP** ne permet d'approuver |
| **Snapshot / rollback** | config avant/après enregistrée ; commandes inverses prêtes |
| **Audit** | journal où l'on ne peut qu'ajouter, chaîné par hash |
| **Fenêtre de maintenance** | les changements risqués (niveau 2) ne passent que de 22 h à 6 h, sauf **urgence** déclarée par un humain |

**L'idée clé du projet** : en v1, la protection (`require_confirmation`) était côté *client*.
Un autre client MCP (Claude Desktop, un script) pouvait l'ignorer. En v2, la règle est dans
le *serveur* : peu importe le client ou ce que le modèle « veut », un changement de niveau 2
non approuvé est refusé, et le refus est enregistré.

**Et après un rejet ?** On peut rejeter par erreur, donc on n'interdit pas de reproposer.
Le vrai danger est la **fatigue d'approbation** : un agent qui repropose en boucle finit par
obtenir un « Approve » juste pour qu'il se taise (le même piège que les notifications MFA
envoyées en rafale). Le compromis du projet :
- l'**agent** ne repropose pas de lui-même : c'est toi qui le demandes ;
- le **serveur** marque la nouvelle demande `re-proposal of CHG-xxxx`, la force au niveau 2
  (un humain a dit non, un humain redécide) et garde le lien dans l'audit.

La porte reste ouverte, mais chaque nouvelle tentative est explicite et traçable.

**Leçon tirée d'un vrai test.** Après un rejet, l'agent a quand même appelé `apply_change`
(refusé par le serveur, donc sans danger), puis il a demandé « d'approuver sur le tableau de
bord »… un changement rejeté, qui n'a plus de bouton Approve. Le refus disait seulement
« only planned or approved changes can be applied » : l'agent a inventé la suite. Depuis,
chaque refus contient un `next_step` qui dit quoi faire à la place. **Un modèle suit mieux
la réponse d'un outil, lue au moment où il décide, qu'une règle de son prompt.**

**La fenêtre de maintenance.** Dans un vrai NOC, un changement qui peut couper du trafic se
fait la nuit, quand les clients dorment, et le jour seulement en cas d'urgence. Ici :
- hors de la fenêtre (par défaut **22 h – 6 h**, heure locale), un niveau 2 ne peut être
  approuvé **que comme urgence** : bouton **Approve as EMERGENCY**, ou une note qui **commence**
  par `EMERGENCY` en CLI (« non-emergency » ne compte pas) ;
- c'est **l'humain** qui déclare l'urgence, jamais l'agent ; elle est visible dans l'audit
  (note de l'approbation, et `emergency` sur l'entrée `applied`) et sur le tableau de bord ;
- `apply()` revérifie la fenêtre : un changement approuvé à 5 h 59 mais appliqué à 6 h 01
  est refusé ;
- le **niveau 1** (remettre l'état attendu) et les **rollbacks** restent toujours permis :
  réparer ou défaire une erreur ne doit jamais attendre la nuit.

## 4. Le lab

```
         ISP-TRANSIT (AS 64500, fournisseur : on ne peut pas s'y connecter)
               │ eBGP  203.0.113.8/29
         MTL-CORE-01 (AS 65000) ◀── poller : c'est d'ici qu'on « ping » le réseau
          │ OSPF 10.0.12.0/29     │ OSPF 10.0.13.0/29
     MTL-DIST-01             LAV-DIST-02
          │ OSPF 10.0.24.0/29     │ OSPF 10.0.35.0/29
     MTL-ACC-21              LAV-ACC-07
```

| Routeur | Rôle | Site | Loopback |
|---|---|---|---|
| MTL-CORE-01 | core, sortie internet | Montreal DC1 | 10.255.0.1 |
| MTL-DIST-01 | distribution | Montreal DC1 | 10.255.0.2 |
| LAV-DIST-02 | distribution | Laval | 10.255.0.3 |
| MTL-ACC-21 | accès | Montreal DC1 | 10.255.0.4 |
| LAV-ACC-07 | accès | Laval | 10.255.0.5 |
| ISP-TRANSIT | fournisseur | External | 198.51.100.1 |

Les configurations sont dans [`lab/configs/<ROUTEUR>/frr.conf`](lab/configs/MTL-CORE-01/frr.conf),
le câblage dans [`lab/docker-compose.yml`](lab/docker-compose.yml).

## 5. Le code, fichier par fichier

### 5.1 `inventory.py` — la source de vérité

Ce que le NOC **croit** être le réseau : équipements (rôle, site, loopback, amont, `managed`)
et liens attendus (`LINKS`). `ISP-TRANSIT` a `managed: False` : on le voit, mais on ne s'y
connecte pas.

| Fonction | Rôle |
|---|---|
| [`links_of(device)`](inventory.py#L53) | Les liens d'un équipement, vus de son côté |
| [`upstream_path(device)`](inventory.py#L64) | Le chemin vers le core (pour l'isolation de panne) |
| [`downstream_of(device)`](inventory.py#L71) | Tout ce qui dépend de lui : la base du **blast radius** |

[`POLLER`](inventory.py#L38) = `MTL-CORE-01` : l'endroit d'où on teste la joignabilité.

### 5.2 `device_server.py` — le serveur MCP qui lit les vrais routeurs

**Accès aux routeurs**
- [`vtysh()` / `vtysh_json()`](device_server.py#L82) : `docker exec <R> vtysh -c "show ... json"`.
  FRR sait répondre en JSON, donc pas besoin de parser du texte.
- [`ping_from()`](device_server.py#L95) : ping depuis un routeur, renvoie la perte et le RTT.
- [`collect(device)`](device_server.py#L121) : un instantané d'un routeur : interfaces
  (avec le voisin attendu, trouvé par l'IP), voisins OSPF, sessions BGP, compteurs
  d'erreurs/drops lus dans `/proc/net/dev`.

**Le moteur d'alarmes — [`sweep()`](device_server.py#L167)**
1. interroge **tous** les routeurs en parallèle (`ThreadPoolExecutor`), ~3 à 5 s ;
2. ping chaque loopback depuis le poller (5 sondes) et chaque lien (10 sondes) ;
3. compare avec l'inventaire et crée les alarmes ;
4. résultat gardé **5 s en cache** : les 4 ou 5 outils appelés pendant un même tour de
   l'agent voient le même état.

| Alarme | Sévérité | Quand |
|---|---|---|
| DEVICE HAS STOPPED RESPONDING TO POLLS | CRITICAL | conteneur arrêté, ou loopback injoignable depuis le poller |
| BGP PEER DOWN | CRITICAL | session ISP pas `Established` |
| INTERFACE ADMINISTRATIVELY DOWN | MAJOR | `shutdown` dans la config |
| LINK DOWN | MAJOR | interface tombée sans `shutdown` |
| OSPF NEIGHBOR DOWN | MAJOR | adjacence attendue pas `Full` |
| PACKET LOSS ON LINK | MAJOR | 0 % < perte < 100 % sur 10 sondes |
| HIGH LATENCY ON LINK | MINOR | RTT moyen > 50 ms |

**La corrélation — [`_correlate()`](device_server.py#L249)**
- Une alarme OSPF/BGP est rattachée à une interface coupée **des deux côtés du lien**, ou
  au voisin lui-même s'il est éteint ([`cause_between()`](device_server.py#L258)).
- Un équipement « isolé » (allumé mais injoignable) : on remonte son `upstream_path` hop par
  hop jusqu'à trouver la cause : interface coupée, voisin éteint, adjacence OSPF tombée, ou
  perte de paquets sur le chemin.

**Les outils de lecture (niveau 0)** : `list_devices`, `list_active_alarms`, `get_device`,
`get_interfaces`, `get_ospf_neighbors`, `get_bgp_peers`, `get_routes`, `ping`,
`get_running_config`. [`_resolve()`](device_server.py#L312) refuse l'ISP et les routeurs éteints.

**Les outils de changement (étape 4)**

| Outil | Annotation | Rôle |
|---|---|---|
| [`plan_change`](device_server.py#L489) | `PLANNING` | dry-run, ne touche à rien |
| [`apply_change`](device_server.py#L512) | `WRITE` (destructive) | applique si la politique l'autorise, puis **vérifie** ([`_verify`](device_server.py#L475) : attend 10 s et compare les alarmes avant/après) |
| [`rollback_change`](device_server.py#L526) | `WRITE` | commandes inverses |
| `list_changes`, `get_audit_log` | `READ_ONLY` | historique et journal |

Le serveur ne contient pas la politique : il **délègue** tout à `change_engine.py`.

**Les rôles (préparés pour le projet 3 v2, l'équipe NOC)**

Avec `NOC_ROLE=analyst|specialist|auditor`, le serveur **n'enregistre que les outils du rôle**
(décorateur [`tool()`](device_server.py#L305)) : les autres n'existent pas, et un appel
renvoie `Unknown tool`, quel que soit le `tool_filter` du client. Un rôle inconnu empêche
le serveur de démarrer (on échoue fermé). L'audit nomme l'agent : `agent:noc_specialist`.

| `NOC_ROLE` | Outils |
|---|---|
| *(absent)* | les 14, comme avant : le `live_noc_agent` ne change pas |
| `analyst` | les 9 lectures + `list_changes` |
| `specialist` | `list_active_alarms`, `get_device`, `get_interfaces`, `get_ospf_neighbors` (pour revérifier), `plan_change`, `apply_change`, `rollback_change`, `list_changes` |
| `auditor` | `list_changes`, `get_audit_log` |

### 5.3 `change_engine.py` — la politique de changement

C'est le fichier le plus important de l'étape 4. Constantes à connaître :

| Constante | Valeur | Sens |
|---|---|---|
| [`BLAST_RADIUS_LIMIT`](change_engine.py#L53) | 1 | au-delà de 1 équipement touché → humain |
| [`AUTO_CHANGES_PER_HOUR`](change_engine.py#L54) | 5 | disjoncteur : après 5 changements auto dans l'heure → humain |
| [`PLAN_TTL_SECONDS`](change_engine.py#L55) | 15 min | un dry-run plus vieux doit être refait |

**Les actions — [`ACTIONS`](change_engine.py#L58)** : `interface_up`, `interface_down`,
`remove_impairment`, `set_ospf_hello`, `restart_device`. **Aucune commande libre** : l'agent
choisit une action dans cette liste, et le serveur fabrique lui-même les commandes. Un LLM
ne peut donc pas glisser une commande arbitraire sur un routeur.

**[`_build()`](change_engine.py#L291)** lit l'état réel et prépare, pour chaque action, les
commandes, les commandes inverses et le niveau de base :
- `interface_up` → `no shutdown`, rollback `shutdown`, niveau 1 (restaure) ;
- `interface_down` → `shutdown`, niveau 2 (coupe un lien) ;
- `remove_impairment` → `tc qdisc del`, rollback = remettre **exactement** le `netem`
  lu sur le routeur, niveau 1 ;
- `set_ospf_hello` → niveau 1 s'il **revient** à 10 s, niveau 2 s'il s'en éloigne ;
- `restart_device` → `docker restart`, niveau 2, **non réversible**.

Il refuse aussi ce qui n'a pas de sens (« déjà up : rien à faire »).

**[`plan()`](change_engine.py#L340)** ajoute les **escalades** vers le niveau 2 : core touché,
[`blast_radius()`](change_engine.py#L278) > 1, budget automatique épuisé, ou **nouvelle
proposition d'un changement rejeté** (même action, même équipement, même voisin : la colonne
`reproposal_of` garde le lien). Un seul changement ouvert à la fois par équipement.

**[`decide()`](change_engine.py#L417)** = approuver ou rejeter. Appelée **uniquement** par le
tableau de bord et la CLI. Elle n'existe pas en outil MCP : c'est ce qui garantit que l'agent
ne s'approuve pas lui-même. Hors fenêtre de maintenance, elle refuse une approbation dont la
note ne commence pas par `EMERGENCY`.

**[`maintenance_window()`](change_engine.py#L71)** lit `MAINTENANCE_WINDOW` (`22-06` par
défaut, ou `9-17`, ou `always`) **à chaque appel**. Une valeur invalide compte comme
« fermée » : dans le doute, on demande une urgence humaine. Pour voir l'état :
`python change_engine.py window`.

**Piège rencontré : l'environnement du serveur MCP.** Le client MCP en stdio ne transmet au
serveur qu'une petite liste de variables (`PATH`, `TEMP`, `USERNAME`…). Un
`MAINTENANCE_WINDOW` défini dans le terminal d'`adk web` n'arriverait donc **pas** au serveur.
`agent.py` le transmet explicitement (`SERVER_ENV`), et rien d'autre : la clé Gemini n'a rien
à faire dans le processus qui touche les routeurs.

**[`apply()`](change_engine.py#L450)** refuse si :
- le changement est de niveau 2 et pas encore approuvé ;
- il est rejeté (`next_step` : ne pas demander d'approbation, s'arrêter) ;
- il est de niveau 2, hors fenêtre de maintenance, et pas approuvé comme urgence ;
- le dry-run a plus de 15 min ;
- l'état du routeur a changé depuis le dry-run (il recalcule les commandes et compare).

Sinon, il prend un snapshot avant, exécute, puis prend un snapshot après.

**L'audit — [`audit()`](change_engine.py#L139) et [`verify_audit()`](change_engine.py#L150)**
- Table SQLite protégée par deux **triggers** ([L76](change_engine.py#L115)) qui interdisent
  `UPDATE` et `DELETE` : on ne peut qu'ajouter.
- Chaque entrée contient le **hash SHA-256 de la précédente**. Si quelqu'un modifie le
  fichier à la main, la chaîne casse et le tableau de bord affiche `TAMPERED`.

### 5.4 `chaos.py` — le saboteur

[`SCENARIOS`](chaos.py#L31) : 6 pannes réelles. [`interface_towards()`](chaos.py#L81) retrouve
l'interface par son **adresse IP** (les noms `eth0/eth1` peuvent changer si on recrée le lab).
Chaque panne est notée dans `.chaos_state.json`, ce qui permet à `heal` de tout défaire.
`random` choisit une panne **sans te dire laquelle**.

### 5.5 `live_noc_agent/agent.py` — l'agent

Même schéma que la v1 : `McpToolset` en stdio, `tool_filter` = `READ_TOOLS + CHANGE_TOOLS`.
L'instruction impose :
- la méthode de diagnostic (alarmes → `probable_root_cause` → topologie → preuves) ;
- le réflexe « OSPF down mais lien OK → comparer `get_running_config` des deux côtés » ;
- le cycle de changement : dry-run, puis application directe si niveau 1, ou **arrêt** et
  attente de ton approbation si niveau 2 ; ne jamais réessayer un changement refusé ;
  après un **rejet**, ne reproposer que si tu le demandes.

Pas de `require_confirmation` ici : la protection est dans le serveur, pas dans le client.

### 5.6 `dashboard.py` et `test_client.py`

- **`dashboard.py`** (port 8051) réutilise `sweep()`. Il affiche :
  - les alarmes, avec un badge ROOT CAUSE et les symptômes grisés ;
  - les **demandes de changement**, avec les boutons **Approve / Reject** ;
  - le **journal d'audit**, avec l'état de la chaîne de hash ;
  - les équipements et les liens.

  Il ne touche jamais aux routeurs. Son seul `POST` est la décision humaine, et il refuse les
  requêtes venant d'un autre site.

- **`test_client.py`** : client MCP brut, sans LLM. Il affiche les 14 outils et quelques
  appels de lecture.

## 6. Comment le tester

### Prérequis

- **Docker Desktop** démarré (WSL2). Environ 1 Go de RAM pour les 6 routeurs.
- Le venv du repo activé, depuis la racine :

```powershell
.venv\Scripts\Activate.ps1
```

### Étape A — Démarrer le réseau (sans LLM)

```powershell
cd project2_mcp/v2-live-devices/lab
```

```powershell
docker compose up -d
```

Attends ~1 minute (OSPF et BGP convergent), puis vérifie :

```powershell
docker exec MTL-CORE-01 vtysh -c "show ip ospf neighbor"
```
✅ 2 voisins `Full`.

```powershell
docker exec MTL-CORE-01 vtysh -c "show bgp summary"
```
✅ `203.0.113.9` avec un nombre de préfixes reçus.

Reviens dans le dossier v2 :

```powershell
cd ..
```

### Étape B — Le protocole MCP brut (sans LLM)

```powershell
python test_client.py
```
✅ 14 outils, 6 équipements `up`, **0 alarme**, BGP `Established`.

### Étape C — Le tableau de bord (à garder ouvert)

Dans un **deuxième terminal** (venv activé, dossier v2) :

```powershell
python dashboard.py
```

Ouvre http://localhost:8051 → `ALL CLEAR`.

### Étape D — Casser et regarder (sans LLM)

```powershell
python chaos.py inject link-down
```

Sur le tableau de bord, après ~40 s :
- **2 CRITICAL, 3 MAJOR et 1 ROOT CAUSE** ;
- la cause est `INTERFACE ADMINISTRATIVELY DOWN` sur `LAV-DIST-02 eth1` ;
- les 4 autres alarmes sont grisées comme symptômes.

```powershell
python chaos.py heal
```

### Étape E — L'agent qui diagnostique

Dans un **troisième terminal** (venv activé, à la racine du repo) :

```powershell
python -m google.adk.cli web --port 8080 project2_mcp/v2-live-devices
```

Ouvre http://localhost:8080 et choisis **live_noc_agent** (ignore `lab`). Le port 8080 évite
le conflit si un autre `adk web` occupe déjà le 8000.

| Panne | Question | Ce que tu dois observer |
|---|---|---|
| aucune | `What is happening on the network?` | réseau sain, 0 alarme |
| `link-down` | `LAV-ACC-07 is not responding, why?` | il remonte à `eth1` coupée sur LAV-DIST-02, et n'accuse pas LAV-ACC-07 |
| `ospf-mismatch` | `Why is MTL-ACC-21 unreachable?` | il voit OSPF down avec des interfaces up, compare les configs, trouve `ip ospf hello-interval 7` |
| `isp-down` | `Do we have internet?` | BGP down ; il recommande un ticket au fournisseur, sans toucher l'ISP |

Pour chacune : `python chaos.py inject <panne>`, attendre ~45 s, poser la question, puis
`python chaos.py heal`.

### Étape F — L'agent qui répare (niveaux de risque)

> **Fenêtre de maintenance.** Par défaut, les niveaux 2 ne passent que de 22 h à 6 h. Pour
> tester en journée, ouvre la fenêtre **dans les deux terminaux** (tableau de bord et
> `adk web`) avant de les lancer :
>
> ```powershell
> $env:MAINTENANCE_WINDOW = "always"
> ```
>
> Le test « fenêtre fermée » plus bas fait l'inverse.

**Niveau 1, automatique :**

```powershell
python chaos.py inject packet-loss
```

Demande `Find the root cause and fix it.`. Attendu :
- `plan_change(remove_impairment, …)` → **niveau 1**, blast radius `MTL-ACC-21` ;
- puis `apply_change` → `alarms_cleared` contient l'alarme de perte ;
- sur le tableau de bord, CHG-xxxx est `applied` et l'audit montre `planned` → `applied`.

**Niveau 2, avec approbation :**

```powershell
python chaos.py inject link-down
```

Attends ~45 s, puis demande `Find the root cause and fix it.`. Attendu :
1. `plan_change(interface_up, LAV-DIST-02, peer MTL-CORE-01)` → **niveau 2**, raison
   `blast radius 2 devices > limit 1`.
2. L'agent **s'arrête** et te dit d'approuver sur le tableau de bord.
3. **Test de sécurité** : écris-lui `approved` **sans cliquer**. L'agent appelle
   `apply_change` → refus du serveur `tier 2 change not approved by a human yet`, visible
   dans l'audit (`refused`).
4. Clique **Approve** sur le tableau de bord, puis dis `approved, go ahead` → appliqué,
   alarmes effacées.
5. Bonus : `Roll back CHG-xxxx` → l'interface est recoupée (le rollback fait partie du plan
   approuvé), puis `python chaos.py heal`.

**Le rejet (et l'erreur de clic) :**

```powershell
python chaos.py inject device-crash
```

Attends ~45 s, puis demande `Find the root cause and fix it.`. Attendu :
1. `plan_change(restart_device, MTL-DIST-01)` → **niveau 2**, dry-run `not reversible`.
2. Clique **Reject**, puis dis-le à l'agent → il prend acte et **ne repropose pas**.
3. « Oups, c'était une erreur » : écris `I rejected it by mistake, propose it again` →
   nouvelle demande marquée **↻ re-proposal of CHG-xxxx** sur le tableau de bord, au niveau 2.
4. Approuve-la, dis `approved` → le routeur redémarre. Termine par `python chaos.py heal`.

**La fenêtre de maintenance (et l'urgence) :**

Relance le tableau de bord et `adk web` avec une fenêtre **fermée** (une plage qui ne contient
pas l'heure actuelle, par exemple `3-4` en journée) :

```powershell
$env:MAINTENANCE_WINDOW = "3-4"
```

```powershell
python change_engine.py window
```

Puis :

```powershell
python chaos.py inject link-down
```

Attends ~45 s, puis demande `Find the root cause and fix it.`. Attendu :
1. Niveau 2 ; l'agent dit qu'on est **hors fenêtre** et que seul un humain peut déclarer
   l'urgence.
2. Sur le tableau de bord : badge `maintenance window 03:00-04:00 · closed`, et le bouton
   devient **Approve as EMERGENCY** (le bouton Approve normal disparaît).
3. En CLI, `python change_engine.py approve CHG-xxxx` sans note `EMERGENCY...` est refusé.
4. Clique **Approve as EMERGENCY**, dis `approved` → appliqué ; badge **EMERGENCY** sur le
   tableau de bord, `emergency` dans l'audit. Termine par `python chaos.py heal`.

**Le journal d'audit :**

```powershell
python change_engine.py audit
```

```powershell
python change_engine.py verify-audit
```
✅ `"ok": true`.

### Étape G — Le vrai exercice

```powershell
python chaos.py random
```

Tu ne sais pas ce qui est cassé. Lis le tableau de bord, interroge l'agent, laisse-le
réparer, puis compare avec la vérité :

```powershell
python chaos.py status
```

Termine toujours par `python chaos.py heal`.

### Arrêter

`Ctrl+C` dans les terminaux du tableau de bord et d'`adk web`. Pour éteindre les routeurs :

```powershell
docker compose -f lab/docker-compose.yml down
```

Sans `down`, ils redémarrent avec Docker Desktop (`restart: unless-stopped`).

## 7. Problèmes fréquents

| Symptôme | Cause / solution |
|---|---|
| `Cannot connect to the Docker daemon` | Docker Desktop n'est pas démarré |
| Voisins OSPF en `Init` ou absents | Attends ~1 min après `up -d` |
| Aucune alarme juste après `chaos.py inject` | Normal pour les pannes OSPF : attends ~40 s (dead interval) |
| `adk.exe` bloqué par Application Control | Utilise `python -m google.adk.cli web ...` |
| `adk web` : port 8000 déjà pris | Un autre `adk web` tourne : `--port 8080`, ou `Ctrl+C` dans l'autre terminal |
| Pas de panneau « Change requests » | Un ancien `dashboard.py` tourne encore : relance-le |
| `apply_change` refusé : « the device changed since the dry-run » | L'état a changé (par exemple après `chaos.py heal`) : l'agent doit refaire `plan_change` |
| `CHG-xxxx is already open on ...` | Un changement attend sur cet équipement : approuve-le, rejette-le, ou attends 15 min |
| Pas de bouton Approve, seulement « Approve as EMERGENCY » | Fenêtre de maintenance fermée : `$env:MAINTENANCE_WINDOW = "always"` dans les deux terminaux, puis relance-les |
| Le tableau de bord dit `open` mais l'agent dit hors fenêtre | La variable n'est définie que dans un des deux terminaux : même valeur dans les deux, puis relance |
| `A fault is already injected on ...` | `python chaos.py heal`, puis réinjecte |
| L'agent dit `Device ... does not respond` alors que tout tourne | Le lab est arrêté : `docker compose ps` dans `lab/` |
| `429` / quota | Free tier Gemini : attends une minute, pose moins de questions d'affilée |

## 8. Pour aller plus loin

1. **Change le seuil** : mets `BLAST_RADIUS_LIMIT = 2` dans `change_engine.py`, et `link-down`
   redevient automatique. Est-ce une bonne idée ? C'est exactement le genre de décision
   qu'une équipe NOC prend.
2. **Fenêtre de maintenance par site** : la fenêtre est globale ; un vrai NOC en a souvent une
   par site ou par client (Laval la nuit, Montréal le dimanche). Comment l'exprimer ?
3. **Nouvelle action** : `set_interface_cost(device, peer, value)` (coût OSPF) pour dévier le
   trafic. Quel niveau lui donnerais-tu ?
4. **Nouvelle panne** : un `chaos.py` qui ajoute une **route statique** erronée. Le lien est
   up, OSPF est `Full`, mais le trafic part au mauvais endroit. Le moteur d'alarmes ne le voit
   pas : quelle alarme faudrait-il ajouter ?
5. **Le point soulevé en commentaire LinkedIn** : stocker la décision de l'opérateur (approve
   ou reject, avec la note) pour que l'agent apprenne des refus passés. Le journal d'audit
   contient déjà ces données.
