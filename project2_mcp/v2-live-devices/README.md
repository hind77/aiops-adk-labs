# Projet 2 · v2 — Live devices

> 📖 **Avant de lancer, lis le [GUIDE](GUIDE.md)** : concepts (OSPF/BGP, alarmes calculées,
> corrélation, gestion des changements), le code fichier par fichier, et un parcours de test
> pas à pas. Ce README est l'aide-mémoire des commandes.

La v1 simule le NOC avec une base SQLite. La v2 remplace la base par de **vrais routeurs
logiciels** (FRRouting) qui tournent dans Docker : les pannes, les sessions BGP et les
tables de routage sont réelles. L'agent devra les diagnostiquer, puis agir dessus avec des
niveaux de risque appliqués par le serveur MCP (approbation humaine pour le critique).

| Étape | Contenu | État |
|---|---|---|
| 1 | Réseau : 6 routeurs FRR, OSPF + eBGP | ✅ |
| 2 | Serveur MCP v2 : outils de lecture via `vtysh`, alarmes calculées, agent ADK | ✅ |
| 3 | Script « chaos » : injection de pannes | ✅ |
| 4 | Actions avec niveaux de risque, dry-run, rollback, journal d'audit | ✅ |
| 5 | Tableau de bord sur l'état réel (avancé pendant l'étape 2) | ✅ |

Coût : 0 $ (Docker en local). Prérequis : Docker Desktop démarré.

## Étape 1 — Le réseau

```
  ISP-TRANSIT (AS 64500) ──eBGP── MTL-CORE-01 (AS 65000)
     198.51.100.0/24              │                    │
                                OSPF                 OSPF
                                  │                    │
                             MTL-DIST-01          LAV-DIST-02
                                  │                    │
                             MTL-ACC-21           LAV-ACC-07
```

- Les noms sont ceux de la v1. `ISP-TRANSIT` est le fournisseur `203.0.113.9 AS 64500`,
  le même pair que l'alarme `BGP PEER DOWN` de la v1.
- Chaque lien est un réseau Docker séparé (`/29`). Docker prend une adresse comme passerelle :
  elle est déplacée en fin de plage pour laisser `.1` / `.2` aux routeurs.
- OSPF (aire 0) relie le réseau interne. `MTL-CORE-01` échange les routes avec le
  fournisseur en eBGP et redistribue entre les deux.
- Les configurations sont dans [`lab/configs/<ROUTEUR>/frr.conf`](lab/configs).

| Routeur | Loopback | Liens |
|---|---|---|
| MTL-CORE-01 | 10.255.0.1 | 203.0.113.10 (ISP), 10.0.12.1, 10.0.13.1 |
| MTL-DIST-01 | 10.255.0.2 | 10.0.12.2, 10.0.24.1 |
| LAV-DIST-02 | 10.255.0.3 | 10.0.13.2, 10.0.35.1 |
| MTL-ACC-21 | 10.255.0.4 | 10.0.24.2 |
| LAV-ACC-07 | 10.255.0.5 | 10.0.35.2 |
| ISP-TRANSIT | 198.51.100.1 | 203.0.113.9 |

### Démarrer

```powershell
cd project2_mcp/v2-live-devices/lab
```
```powershell
docker compose up -d
```

La première fois, Docker télécharge l'image `quay.io/frrouting/frr:10.7.1` (environ 300 Mo).
**Attends environ 1 minute** : OSPF a besoin de ~40 s avant que les voisins passent en `Full`.

### Vérifier

```powershell
docker exec MTL-CORE-01 vtysh -c "show ip ospf neighbor"
```
✅ 2 voisins (10.255.0.2 et 10.255.0.3) en état `Full`.

```powershell
docker exec MTL-CORE-01 vtysh -c "show bgp summary"
```
✅ Le voisin `203.0.113.9` (ISP-TRANSIT) affiche un nombre de préfixes reçus, pas `Active` ni `Idle`.

```powershell
docker exec LAV-ACC-07 vtysh -c "show ip route"
```
✅ Des routes `O>*` (OSPF) vers tout le réseau, y compris `198.51.100.0/24` appris de l'ISP.

```powershell
docker exec LAV-ACC-07 ping -c 2 -I 10.255.0.5 198.51.100.1
```
✅ `0% packet loss` : le trafic traverse access → distribution → core → ISP et revient.

Pour explorer un routeur comme sur un vrai équipement :

```powershell
docker exec -it MTL-CORE-01 vtysh
```
Puis `show running-config`, `show ip ospf interface`… et `exit` pour sortir.

### Arrêter

```powershell
docker compose down
```

Les conteneurs ont `restart: unless-stopped` : s'ils ne sont pas arrêtés, ils redémarrent
avec Docker Desktop.

## Étape 2 — Le serveur MCP qui lit les vrais routeurs

| Fichier | Rôle |
|---|---|
| [`inventory.py`](inventory.py) | La « source de vérité » du NOC (comme un CMDB) : équipements, rôles, sites, liens attendus |
| [`device_server.py`](device_server.py) | Serveur MCP : chaque outil lance de vraies commandes (`docker exec <routeur> vtysh -c "show ..."`) |
| [`test_client.py`](test_client.py) | Client MCP sans LLM, pour voir le protocole et les données brutes |
| [`live_noc_agent/`](live_noc_agent/agent.py) | Agent ADK (lecture seule) qui utilise ce serveur |
| [`dashboard.py`](dashboard.py) | Tableau de bord en direct (port 8051), qui réutilise le moteur d'alarmes du serveur |

### Les outils de lecture (les outils de changement arrivent à l’étape 4)

`list_devices`, `list_active_alarms`, `get_device`, `get_interfaces`, `get_ospf_neighbors`,
`get_bgp_peers`, `get_routes`, `ping`, `get_running_config`, plus la resource `noc://topology`.

`ISP-TRANSIT` appartient au fournisseur : les outils refusent de s'y connecter, on l'observe
seulement à travers la session BGP de `MTL-CORE-01`, comme dans la réalité.

### Comment les alarmes sont calculées

Rien n'est stocké : à chaque appel, le serveur interroge tout le réseau en parallèle
(environ 3 à 5 s) et **compare l'état réel avec l'inventaire**, comme un vrai NMS :

| Alarme | Sévérité | Détectée quand |
|---|---|---|
| DEVICE HAS STOPPED RESPONDING TO POLLS | CRITICAL | le routeur est arrêté, ou son loopback ne répond plus aux pings du poller (`MTL-CORE-01`) |
| BGP PEER DOWN | CRITICAL | la session avec l'ISP n'est pas `Established` |
| INTERFACE ADMINISTRATIVELY DOWN | MAJOR | une interface a été coupée par configuration (`shutdown`) |
| LINK DOWN | MAJOR | une interface est tombée sans `shutdown` |
| OSPF NEIGHBOR DOWN | MAJOR | une adjacence attendue dans l'inventaire n'est pas `Full` |
| PACKET LOSS ON LINK | MAJOR | perte mesurée par 10 pings sur le lien |
| HIGH LATENCY ON LINK | MINOR | RTT moyen > 50 ms sur un lien |

**Corrélation (isolation de panne).** Chaque alarme peut porter `probable_root_cause` :
l'identifiant de l'alarme qui l'explique. Exemple réel, avec l'interface montante de
`LAV-DIST-02` coupée :

```
CRITICAL LAV-ACC-07   DEVICE HAS STOPPED RESPONDING TO POLLS  root: IF_ADMIN_DOWN:LAV-DIST-02:eth1
CRITICAL LAV-DIST-02  DEVICE HAS STOPPED RESPONDING TO POLLS  root: IF_ADMIN_DOWN:LAV-DIST-02:eth1
MAJOR    LAV-DIST-02  INTERFACE ADMINISTRATIVELY DOWN         (c'est la cause)
MAJOR    LAV-DIST-02  OSPF NEIGHBOR DOWN                      root: IF_ADMIN_DOWN:LAV-DIST-02:eth1
MAJOR    MTL-CORE-01  OSPF NEIGHBOR DOWN                      root: IF_ADMIN_DOWN:LAV-DIST-02:eth1
```
5 alarmes, 1 seule cause : c'est ce que l'agent doit dire.

### Tester

Depuis la racine du repo, venv activé, le lab démarré :

```powershell
python project2_mcp/v2-live-devices/test_client.py
```
✅ 9 outils, 6 équipements `up`, **0 alarme**, BGP `Established`, ping LAV-ACC-07 → ISP sans perte.

```powershell
python -m google.adk.cli web project2_mcp/v2-live-devices
```
Ouvre http://localhost:8000 et choisis **live_noc_agent** (ignore l'entrée `lab`, ce n'est
pas un agent). Demande `What is happening on the network?` : réseau sain.

### Le tableau de bord en direct

```powershell
python project2_mcp/v2-live-devices/dashboard.py
```

Ouvre http://localhost:8051. Il interroge les routeurs toutes les 5 s (lecture seule) et affiche :
- les **alarmes**, avec un badge `ROOT CAUSE` sur la cause et les symptômes grisés
  (« ↳ symptom of … ») ;
- les **équipements** : up/down, joignable depuis le poller, voisins OSPF `x/y Full`, état BGP ;
- les **liens** : état de chaque côté, erreurs, drops, et la qualité mesurée (perte, RTT).

Garde-le ouvert pendant que tu provoques une panne : les alarmes apparaissent environ
40 s après le `shutdown`, puis disparaissent après le `no shutdown`.
Il ne remplace pas celui de la v1 (port 8050), qui lit toujours `noc.db`.

## Étape 3 — Provoquer de vraies pannes : `chaos.py`

[`chaos.py`](chaos.py) casse vraiment quelque chose sur les routeurs, garde une trace de ce
qu'il a fait (`.chaos_state.json`) et sait tout réparer. Il retrouve chaque interface par son
adresse IP dans l'inventaire : pas besoin de connaître `eth0` ou `eth1`.

Depuis `project2_mcp/v2-live-devices`, venv activé, lab démarré :

```powershell
python chaos.py list
```

| Scénario | Ce qui est cassé (cible par défaut) | Ce que le NOC doit voir |
|---|---|---|
| `link-down` | `shutdown` de l'interface de `LAV-DIST-02` vers le core | `INTERFACE ADMINISTRATIVELY DOWN` = cause ; OSPF down et équipements isolés = symptômes (~40 s) |
| `device-crash` | `docker stop MTL-DIST-01` (panne de courant) | `MTL-DIST-01` injoignable = cause ; `MTL-ACC-21` isolé derrière lui (~40 s) |
| `isp-down` | `docker stop ISP-TRANSIT` | `BGP PEER DOWN` sur `MTL-CORE-01` (~10 s), le réseau interne reste sain |
| `packet-loss` | 40 % de perte (`tc netem`) entre `MTL-DIST-01` et `MTL-ACC-21` | `PACKET LOSS ON LINK` (~5 s) |
| `latency` | 80 ms de délai entre `LAV-DIST-02` et `LAV-ACC-07` | `HIGH LATENCY ON LINK` (MINOR) (~5 s) |
| `ospf-mismatch` | `ip ospf hello-interval 7` d'un seul côté du lien `MTL-DIST-01` ↔ `MTL-ACC-21` | OSPF down des deux côtés **sans alarme d'interface** : la cause est dans la config (~40 s) |

Injecter une panne précise (cible par défaut, ou une autre) :

```powershell
python chaos.py inject link-down
```

```powershell
python chaos.py inject packet-loss --device LAV-DIST-02 --peer LAV-ACC-07
```

**Le vrai exercice** : une panne au hasard, sans savoir laquelle.

```powershell
python chaos.py random
```

Regarde le tableau de bord (http://localhost:8051), attends ~45 s, puis demande à l'agent
`What is happening on the network? What is the root cause?`. Compare sa réponse avec la vérité :

```powershell
python chaos.py status
```

Tout réparer (toujours à la fin) :

```powershell
python chaos.py heal
```

Les alarmes disparaissent en ~10 s, jusqu'à ~40 s après un crash, le temps qu'OSPF reconverge.

`ospf-mismatch` est le plus difficile : le lien fonctionne (le ping passe), seule l'adjacence
OSPF tombe. L'agent doit aller lire `get_running_config` des deux côtés pour trouver le
`hello-interval` différent, comme un ingénieur après un changement raté.

## Étape 4 — L'agent agit, sous contrôle

L'agent peut maintenant **réparer** les routeurs, mais il ne décide pas seul de ce qu'il a le
droit de faire : c'est [`change_engine.py`](change_engine.py), côté serveur, qui décide.

| Fichier | Rôle |
|---|---|
| [`change_engine.py`](change_engine.py) | Politique de risque, dry-run, snapshot, rollback, journal d'audit, et la CLI d'approbation humaine |
| [`device_server.py`](device_server.py) | 5 nouveaux outils MCP : `plan_change`, `apply_change`, `rollback_change`, `list_changes`, `get_audit_log` |
| [`dashboard.py`](dashboard.py) | Panneau « Change requests » avec boutons **Approve / Reject**, et le journal d'audit |

### Le cycle d'un changement

1. **`plan_change` = dry-run.** Rien n'est modifié. Le serveur lit l'état réel et renvoie les
   commandes exactes, les commandes de rollback, le *blast radius* (les équipements qui
   perdent la connectivité si ça tourne mal) et le **niveau de risque**.
2. **Approbation** (niveau 2 seulement), par un humain : bouton sur le tableau de bord, ou
   `python change_engine.py approve CHG-0002`. **Il n'existe aucun outil MCP pour approuver** :
   l'agent ne peut pas s'auto-approuver, même s'il le voulait.
3. **`apply_change`.** Le serveur refuse un niveau 2 non approuvé, un dry-run de plus de 15 min,
   ou un équipement qui a changé depuis le dry-run. Il prend un snapshot avant/après
   (config, `tc`, interfaces), exécute, puis revérifie les alarmes 10 s plus tard.
4. **`rollback_change`** exécute les commandes inverses affichées dans le dry-run.

**Après un rejet**, l'agent ne repropose pas de lui-même (un agent qui insiste finit par
obtenir un « Approve » par lassitude). Si le rejet était une erreur, demande-lui de
reproposer : le serveur marque la nouvelle demande **↻ re-proposal of CHG-xxxx**, la force au
niveau 2 et garde le lien dans l'audit.

**Fenêtre de maintenance** (`MAINTENANCE_WINDOW`, par défaut `22-06`, heure locale) : hors de
la fenêtre, un niveau 2 ne peut être approuvé et appliqué **que comme urgence**, déclarée par
un humain (bouton **Approve as EMERGENCY**, ou une note qui commence par `EMERGENCY` en CLI). Le niveau 1 et les
rollbacks restent toujours permis. Pour tester en journée : `$env:MAINTENANCE_WINDOW = "always"`
dans les terminaux du tableau de bord et d'`adk web` (`agent.py` transmet la variable au
serveur MCP, que le client stdio n'hérite pas tout seul).

### Les niveaux de risque (décidés par le serveur, jamais par le LLM)

| Niveau | Quand | Effet |
|---|---|---|
| 0 | outils de lecture | toujours permis |
| 1 | l'action **restaure l'état attendu** (`no shutdown`, retirer un `netem`, remettre le hello OSPF par défaut) et touche au plus 1 équipement | **automatique** |
| 2 | l'action peut couper du trafic (`shutdown`, redémarrage) ou s'éloigne de la config de référence | **approbation humaine** |
| 2 (escalade) | elle touche le core (`MTL-CORE-01`), ou le blast radius dépasse 1 équipement, ou plus de 5 changements automatiques dans l'heure (disjoncteur) | **approbation humaine** |

Résultats réels sur le lab :

| Panne (`chaos.py`) | Correction proposée | Niveau | Pourquoi |
|---|---|---|---|
| `packet-loss` | `remove_impairment` MTL-DIST-01 → MTL-ACC-21 | 1 | restaure, blast radius 1 |
| `ospf-mismatch` | `set_ospf_hello` MTL-DIST-01 → MTL-ACC-21 (défaut 10 s) | 1 | restaure la référence |
| `link-down` | `interface_up` LAV-DIST-02 → MTL-CORE-01 | **2** | blast radius 2 (LAV-DIST-02 et LAV-ACC-07) |
| `device-crash` | `restart_device` MTL-DIST-01 | **2** | redémarrage, non réversible |
| `isp-down` | aucune | — | le routeur appartient au fournisseur : ticket |

### Le journal d'audit

Chaque événement est écrit dans `changes.db` (ignorée par git) : `planned`, `approved`,
`rejected`, `refused`, `applied`, `failed`, `rolled_back`, avec l'acteur (`agent`,
`human:dashboard`, `human:cli`).

- **Append-only** : des triggers SQLite interdisent `UPDATE` et `DELETE` sur la table.
- **Infalsifiable sans que ça se voie** : chaque entrée contient le hash SHA-256 de la
  précédente. Modifier le fichier à la main casse la chaîne, et le tableau de bord affiche
  `TAMPERED`.

```powershell
python change_engine.py audit
```

```powershell
python change_engine.py verify-audit
```

### Tester

Relance le tableau de bord pour avoir le nouveau panneau (Ctrl+C, puis) :

```powershell
python dashboard.py
```

**Niveau 1, automatique :**

```powershell
python chaos.py inject packet-loss
```

Demande à l'agent : `Find the root cause and fix it.` Il planifie `remove_impairment`, voit le
niveau 1, l'applique, et la vérification montre l'alarme effacée.

**Niveau 2, avec approbation :**

```powershell
python chaos.py inject link-down
```

Attends ~45 s, puis demande la même chose. L'agent planifie `interface_up` et s'arrête : la
demande apparaît sur le tableau de bord. Clique **Approve**, puis dis à l'agent
`approved, go ahead`. Essaie aussi **Reject**, ou de lui dire « approuvé » *sans* cliquer :
le serveur refuse quand même, et le refus est dans le journal.

À la fin, `python chaos.py heal` remet tout en ordre même si l'agent a déjà réparé
(les commandes sont sans effet sur un équipement déjà sain).

## Problèmes fréquents

| Symptôme | Cause / solution |
|---|---|
| `Cannot connect to the Docker daemon` | Docker Desktop n'est pas démarré |
| Voisins OSPF en `Init` ou absents | Attends ~1 minute après `up -d` |
| BGP reste en `Active` | Vérifie que `ISP-TRANSIT` tourne : `docker compose ps` |
| `Pool overlaps with other one on this address space` | Un autre réseau Docker utilise déjà ces plages : `docker network ls`, puis supprime l'ancien lab avec `docker compose down` |
| L'agent répond `Device ... does not respond` alors que tout est démarré | Docker Desktop est arrêté ou le lab aussi : `docker compose ps` dans `lab/` |
| `apply_change` refusé : « the device changed since the dry-run » | L'état a changé (par ex. `chaos.py heal`) : refais `plan_change` |
| `CHG-xxxx is already open on ...` | Un changement attend sur cet équipement : approuve-le, rejette-le, ou attends 15 min |
| Pas de panneau « Change requests » | Relance `dashboard.py` (l'ancien processus tourne encore) |
| Seulement « Approve as EMERGENCY », pas de bouton Approve | Fenêtre de maintenance fermée : `$env:MAINTENANCE_WINDOW = "always"` dans les deux terminaux, puis relance |
| Erreurs de config au démarrage sous Windows | Les fichiers doivent rester en fins de ligne LF (géré par `lab/.gitattributes`) |
