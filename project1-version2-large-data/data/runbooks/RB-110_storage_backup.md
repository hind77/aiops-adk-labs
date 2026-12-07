# RB-110 — Storage Latency and Backup Failure

- **Domain:** Storage & Backup
- **Typical severity:** P2 (P1 if data loss is possible)
- **Applies to:** SAN/NAS arrays, hyper-converged storage, backup software, snapshots
- **Owner team:** Storage / Backup team

## Symptoms
High I/O latency on VMs and databases, datastore disconnected, RAID degraded/rebuilding,
backup jobs failing or "succeeding" with zero bytes, restore test failure.

## Triage steps
1. Check the array health: failed disks, controller status, rebuild progress, cache battery.
2. Check latency per datastore/LUN and find the noisy neighbour.
3. For backups: check the last successful job per system, job logs, and the size of the backup.
4. Verify that at least one recent restore point is restorable.

## Common causes
Disk failure during RAID rebuild, controller failover, snapshot chains too long,
noisy-neighbour VM, backup misconfigured after a version upgrade, credentials expired.

## Resolution
Replace failed components, move heavy workloads, consolidate snapshots, fix backup jobs
and run a manual backup plus a restore test immediately.

## Escalate if
A second disk fails in the same RAID group, or no valid backup exists for a production system.

## Do not
Do not trust a backup that has never been restored.
