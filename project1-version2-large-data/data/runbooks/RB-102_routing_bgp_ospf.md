# RB-102 — Routing Protocol Failure (BGP / OSPF)

- **Domain:** Network
- **Typical severity:** P2 (P1 if it is the last path to the internet or to a data center)
- **Applies to:** Edge, core and data-center routers running BGP or OSPF
- **Owner team:** Network Engineering (Routing)

## Symptoms
BGP neighbour leaves Established, OSPF adjacency stuck in EXSTART/EXCHANGE, routes missing
from the routing table, traffic blackholed or taking a suboptimal path.

## Triage steps
1. `show bgp summary` / `show ip ospf neighbor`: which sessions are down and since when?
2. Check the logs for the reason: hold timer expired, notification received, max-prefix
   exceeded, authentication failure, MTU mismatch.
3. Check the underlying interface for errors or flaps (see RB-101).
4. Compare the number of prefixes received with the usual baseline: a sudden jump means a
   route leak; a sudden drop means a withdrawal or filtering problem.
5. Review recent changes to route-maps, prefix-lists, filters or peer configuration.

## Common causes
Physical link flaps, MTU mismatch (OSPF EXSTART, large BGP updates dropped), max-prefix limit
hit after a peer leaks a full table, filter removed during an upgrade, expired MD5 key,
route hijack by a third party announcing more-specific prefixes.

## Resolution
Fix the underlying cause (link, MTU, filter), then reset the session in a maintenance window
if needed. For a route hijack, announce more-specific prefixes and contact the upstream
providers and the offending network.

## Escalate if
Customer-facing prefixes are unreachable from the internet, or a route leak is propagating to other networks.

## Do not
Do not raise or remove a max-prefix limit without understanding why it was hit.
Do not clear all BGP sessions at once.
