# RB-114 — Security Incident First Response

- **Domain:** Security
- **Typical severity:** P1
- **Applies to:** Malware/ransomware, compromised accounts, data exfiltration
- **Owner team:** SOC / CSIRT

## Symptoms
EDR alert, files renamed with unknown extensions and ransom notes, impossible-travel logins,
MFA push spam reported by a user, unusual outbound traffic.

## Triage steps
1. Confirm the alert and its scope (hosts, accounts, time of first activity).
2. Contain: isolate infected hosts from the network (EDR isolation, switch port), disable or
   reset compromised accounts, revoke sessions and tokens.
3. Preserve evidence: do not power off or reimage before the CSIRT decides.
4. Check backups are offline/immutable and not affected.

## Common causes
Phishing, MFA fatigue, exposed RDP/VPN without MFA, unpatched internet-facing systems,
reused passwords.

## Resolution
Eradicate (remove malware, close the entry point), restore from clean backups, reset
credentials, monitor for re-entry. Follow legal and notification obligations.

## Escalate if
Always: notify the CSIRT and management immediately.

## Do not
Do not pay or contact attackers yourself. Do not wipe machines before evidence is collected.
