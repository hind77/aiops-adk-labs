# Projet 2 · v2 — Live devices (en cours)

La v1 simule le NOC avec une base SQLite. La v2 remplace la base par de **vrais routeurs
logiciels** (FRRouting) qui tournent dans Docker : les pannes, les sessions BGP et les
tables de routage sont réelles. L'agent devra les diagnostiquer, puis agir dessus avec des
niveaux de risque appliqués par le serveur MCP (approbation humaine pour le critique).

| Étape | Contenu | État |
|---|---|---|
| 1 | Réseau : 6 routeurs FRR, OSPF + eBGP | ✅ |
| 2 | Serveur MCP v2 : outils de lecture via `vtysh` | à faire |
| 3 | Script « chaos » : injection de pannes | à faire |
| 4 | Actions avec niveaux de risque, dry-run, rollback, journal d'audit | à faire |
| 5 | Tableau de bord sur l'état réel | à faire |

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

## Problèmes fréquents

| Symptôme | Cause / solution |
|---|---|
| `Cannot connect to the Docker daemon` | Docker Desktop n'est pas démarré |
| Voisins OSPF en `Init` ou absents | Attends ~1 minute après `up -d` |
| BGP reste en `Active` | Vérifie que `ISP-TRANSIT` tourne : `docker compose ps` |
| `Pool overlaps with other one on this address space` | Un autre réseau Docker utilise déjà ces plages : `docker network ls`, puis supprime l'ancien lab avec `docker compose down` |
| Erreurs de config au démarrage sous Windows | Les fichiers doivent rester en fins de ligne LF (géré par `lab/.gitattributes`) |
