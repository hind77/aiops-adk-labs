# RB-001 — Device Has Stopped Responding to Polls

- **Alarm family:** Reachability
- **Typical severity:** CRITICAL
- **Applies to:** Any SNMP-managed device (routers, switches, firewalls, load balancers)
- **Owner team:** NOC Level 1, escalate to Network Engineering

## Symptoms
The monitoring platform raises "DEVICE HAS STOPPED RESPONDING TO POLLS". The device model
turns red and downstream devices may be suppressed (shown grey) because their only path
runs through this device.

## Triage steps
1. Check whether the device is in a planned maintenance window. If it is, acknowledge the
   alarm with the change number and stop.
2. Check how many devices went unreachable at the same time. If several devices behind the
   same upstream router are down, treat the upstream device as the root cause and work that
   alarm instead.
3. Ping the management IP from the monitoring server. If ping works but SNMP fails, go to
   the "SNMP-only failure" section.
4. Check the upstream interface on the neighbour device (`show interface <port>`). Look for
   a link-down event in the last 15 minutes.
5. If the device answers neither ping nor SNMP and the upstream port is down, open a P2
   incident for field services (power or hardware).

## SNMP-only failure
- Confirm the SNMP community string or SNMPv3 credentials were not rotated recently.
- Check the device ACL that allows the monitoring server's IP to poll on UDP/161.
- Check CPU on the device: an overloaded control plane can drop SNMP requests (see RB-004).

## Escalation
Escalate to Network Engineering if the device is a core or distribution router, or if more
than 20 downstream devices are impacted.

## Closure
Clear the alarm only after two successful polling cycles. Document root cause in the ticket.
