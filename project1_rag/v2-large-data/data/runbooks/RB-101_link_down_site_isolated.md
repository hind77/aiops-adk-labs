# RB-101 — Link Down / Site Isolated

- **Domain:** Network
- **Typical severity:** P2 (P1 if a whole site or data center is isolated)
- **Applies to:** WAN links, uplinks, carrier circuits, SD-WAN edges
- **Owner team:** Network Operations

## Symptoms
Interface down alarms, routing adjacencies lost, a group of devices behind the same uplink
stops responding at the same time. Users at a branch report "no network".

## Triage steps
1. Confirm the scope: which devices are unreachable, and do they share an upstream path?
2. Check the interface on both ends: `show interface <port>`, optical RX/TX levels, error counters.
3. Check whether the backup path (second circuit, LTE, SD-WAN overlay) took over. If not, check
   the route preference, tracking objects and route-maps that should trigger the failover.
4. Check for planned maintenance by the carrier or internal change tickets on the path.
5. If the physical layer is down on our side and RX light is absent, open a ticket with the
   carrier with circuit ID, timestamps and light levels.

## Common causes
Fiber cut by construction work, failed optic (SFP), carrier maintenance, power loss at the
remote cabinet, misconfigured failover that never triggers.

## Resolution
Restore the primary path (carrier repair, optic swap) or force traffic to the backup path.
Verify end-to-end reachability and that routing converged back to the primary afterwards.

## Escalate if
The site has no working backup path for more than 15 minutes, or the carrier gives no ETA within 1 hour.

## Do not
Do not bounce interfaces repeatedly on a production core link: it causes routing churn for every site.
