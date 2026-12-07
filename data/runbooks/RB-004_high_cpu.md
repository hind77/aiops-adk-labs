# RB-004 — High CPU Utilization on Switch or Router

- **Alarm family:** Performance
- **Typical severity:** MINOR above 80 % for 10 min, MAJOR above 95 % for 5 min
- **Applies to:** Catalyst 9300 / 9500 access and distribution switches, ISR/ASR routers
- **Owner team:** NOC Level 1, escalate to Network Engineering

## Symptoms
CPU threshold alarm from the monitoring platform. Side effects: slow CLI, dropped SNMP polls
(device may also look unreachable, see RB-001), routing protocol flaps.

## Triage steps
1. Identify the top processes: `show processes cpu sorted | exclude 0.00`.
2. If the top process is SNMP ENGINE, check whether a new poller or a too-aggressive polling
   interval was added recently. Reduce polling or bulk-walk scope.
3. If the top process is related to ARP or IP Input, suspect a broadcast storm or a loop:
   check spanning-tree topology changes (`show spanning-tree detail | include ieee|occurr`).
4. If the CPU is high due to interrupts, traffic is being punted to the CPU: check for
   ACL logging or features forcing software switching.
5. Correlate with recent changes (last 24 h) in the change management system.

## Escalation
Escalate if CPU stays above 95 % for more than 15 minutes or routing protocols start flapping.

## Closure
Close when CPU is below 70 % for 30 minutes.
