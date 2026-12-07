# RB-106 — Disk Full / Inode Exhaustion

- **Domain:** Systems
- **Typical severity:** P2 (P1 for a database volume)
- **Applies to:** Linux/Windows file systems, database volumes, container hosts
- **Owner team:** Systems Operations

## Symptoms
"No space left on device", application cannot write logs or temp files, database stops
accepting writes, Kubernetes node reports DiskPressure.

## Triage steps
1. `df -h` for space and `df -i` for inodes: a volume can be full of inodes with free space left.
2. Find the big consumers: `du -xh / --max-depth=2 | sort -h`, `ncdu`.
3. Look for deleted files still held open: `lsof +L1`.
4. Check log rotation (logrotate), core dumps, old backups, container images.

## Common causes
Log rotation broken, debug logging left on, millions of small session/cache files,
database transaction logs or WAL not archived, unused container images.

## Resolution
Free space safely (compress/move old logs, prune images, purge caches), fix rotation,
restart the process holding deleted files, then extend the volume if growth is normal.

## Escalate if
A database volume is above 95 % or the cause cannot be identified within 30 minutes.

## Do not
Never delete database data files, transaction logs or WAL files by hand.
