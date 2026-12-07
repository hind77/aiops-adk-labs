# RB-112 — Cloud and Kubernetes Incidents

- **Domain:** Cloud & Containers
- **Typical severity:** P2, P1 for a region-wide provider outage
- **Applies to:** AWS, Azure, GCP, Kubernetes clusters, managed services
- **Owner team:** Platform / Cloud Ops

## Symptoms
Pods in CrashLoopBackOff or Pending, nodes NotReady, autoscaling not adding capacity,
"quota exceeded", API calls failing with 401/403, a whole region degraded.

## Triage steps
1. Check the provider status page and your account health dashboard.
2. Kubernetes: `kubectl get pods -A`, `kubectl describe pod`, `kubectl logs --previous`,
   `kubectl get events --sort-by=.lastTimestamp`, node conditions.
3. Check recent changes to manifests, ConfigMaps, Secrets, Helm releases.
4. Check service quotas and limits, and the expiry of credentials, keys and tokens.

## Common causes
Bad config or missing secret, image pull failure, resource limits too low, node disk
pressure, quota reached, rotated or expired credentials, provider regional outage.

## Resolution
Roll back the release, fix the config/secret, raise quotas, rotate credentials, or fail
over to another region if the architecture allows it.

## Escalate if
A provider regional outage affects production and no failover is possible.

## Do not
Do not delete and recreate production resources hoping it fixes the problem.
