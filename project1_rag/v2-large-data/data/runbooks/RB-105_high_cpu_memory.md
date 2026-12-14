# RB-105 — High CPU / Memory Exhaustion on Servers

- **Domain:** Systems
- **Typical severity:** P3, P2 if the service degrades
- **Applies to:** Linux and Windows servers, VMs, containers
- **Owner team:** Systems Operations

## Symptoms
CPU at 100 %, load average far above core count, swap usage, OOM killer messages,
"Too many open files", slow responses or process crashes.

## Triage steps
1. Identify the top process: `top`/`htop`, `ps aux --sort=-%cpu`, Windows Task Manager / `Get-Process`.
2. Memory: `free -m`, `dmesg -T | grep -i oom`, process RSS growth over time (leak?).
3. Check limits: `ulimit -n`, `/proc/<pid>/limits`, number of open files `ls /proc/<pid>/fd | wc -l`.
4. Correlate with events: deployment, cron job, traffic spike, time change.
5. Check if the process is stuck in a loop (high CPU with no useful work), e.g. regex backtracking or a kernel timer bug.

## Common causes
Memory leak, runaway or overlapping cron jobs, inefficient regex, traffic spike,
file descriptor leak, kernel bug (e.g. leap second), antivirus scans.

## Resolution
Restart the faulty process (short-term), roll back the change, raise limits if justified,
add capacity. Capture a heap dump / thread dump before restarting if possible.

## Escalate if
The same process exhausts resources again within 24 hours after a restart.

## Do not
Do not just reboot repeatedly without capturing evidence (dumps, logs).
