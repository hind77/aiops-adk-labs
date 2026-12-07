# RB-113 — Alarm Storm and Event Correlation

- **Domain:** Network
- **Typical severity:** Based on the root event
- **Applies to:** Monitoring systems (NMS, APM), event correlation
- **Owner team:** NOC

## Symptoms
Dozens or hundreds of alarms within a few minutes, often all "unreachable", from one site
or one dependency.

## Triage steps
1. Do not work alarms one by one. Group them by site, upstream device, service and time.
2. Find the first alarm in time and the common upstream dependency.
3. Check maintenance windows and change tickets for that dependency.
4. Suppress child alarms and open one incident on the root event.

## Common causes
Upstream device or link failure, planned maintenance without suppression, monitoring
server or collector failure (false storm), power loss at a site.

## Resolution
Fix or confirm the root event; when it recovers, check that all children clear.
Add the missing maintenance suppression or dependency in the monitoring tool.

## Escalate if
The storm is not explained by a known maintenance within 10 minutes.

## Do not
Do not dispatch field technicians for each child alarm.
