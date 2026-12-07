# RB-111 — Time Synchronisation Problems (NTP, Leap Second)

- **Domain:** Systems
- **Typical severity:** P2
- **Applies to:** NTP servers, domain controllers, Kerberos, databases, distributed systems
- **Owner team:** Systems Operations

## Symptoms
Kerberos/Active Directory login failures ("clock skew too great"), TLS errors "certificate
not yet valid", log timestamps out of order, high CPU after a leap second.

## Triage steps
1. Compare time on the affected host and a reference: `timedatectl`, `chronyc tracking`,
   `w32tm /query /status`.
2. Check NTP sources reachability (UDP 123 through firewalls).
3. Check the domain time hierarchy (PDC emulator syncing to a reliable source).

## Common causes
NTP blocked by firewall, VM clock drift after host suspend, wrong time source, leap second
handling bugs.

## Resolution
Fix the NTP source, force a resync, restart time-sensitive services. For a leap-second bug,
reset the system clock or reboot, and use leap smearing in the future.

## Escalate if
Domain controllers disagree on time or authentication is failing company-wide.

## Do not
Do not jump the clock backwards on a running database server.
