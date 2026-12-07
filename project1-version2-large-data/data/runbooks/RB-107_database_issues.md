# RB-107 — Database Degradation (Connections, Replication, Locks)

- **Domain:** Database
- **Typical severity:** P2, P1 if writes are impossible
- **Applies to:** PostgreSQL, MySQL, SQL Server, Oracle, managed cloud databases
- **Owner team:** DBA

## Symptoms
"Too many connections", connection pool timeouts, replication lag growing, deadlocks,
slow queries, primary/replica failover, read-only mode.

## Triage steps
1. Active sessions and what they wait on (`pg_stat_activity`, `SHOW PROCESSLIST`, `sp_who2`).
2. Long-running or blocking queries; recent schema or index changes; query plan changes.
3. Replication status and lag (`pg_stat_replication`, `SHOW REPLICA STATUS`).
4. Disk space for data and transaction logs (see RB-106).
5. Before any failover: confirm which node is the real primary and that replicas are in sync.

## Common causes
Slow query holding connections, missing index after a release, connection leak in the app,
long transaction blocking vacuum or replication, network partition triggering an automatic
failover (split-brain risk), log volume full.

## Resolution
Kill the blocking session (with app owner approval), add the missing index, roll back the
release, increase pool limits only if justified. After a failover, reconcile data before
allowing writes on both sides.

## Escalate if
Data inconsistency is suspected, or a manual failover is required.

## Do not
Do not run destructive commands (DROP, DELETE, rm on data directories) without verifying
the host name and role twice and having a tested backup.
