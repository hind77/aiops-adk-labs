# RB-109 — Incident After a Change or Deployment

- **Domain:** Deployment & Change
- **Typical severity:** Depends on impact
- **Applies to:** Software deployments, configuration pushes, network changes, content/security updates
- **Owner team:** Change owner + Incident Manager

## Symptoms
Errors or outage starting minutes after a deployment, a config push, a maintenance
command or an automatic update. Often global and sudden.

## Triage steps
1. Ask first: "What changed?" Check the change calendar, CI/CD history, config management
   commits and vendor update feeds for the last 2 hours.
2. Correlate the start of the errors with the change timestamp.
3. Identify the blast radius: one region, one canary, or everywhere at once?
4. Decide quickly: roll back / disable the feature flag / stop the rollout.

## Common causes
Bug triggered only in production conditions, typo in a command or parameter, config
applied to more targets than intended, rollout without canary, dependency on the system
being changed (e.g. status page hosted on the failing service).

## Resolution
Roll back first, investigate later. Verify recovery with metrics, then hold all related
changes until the root cause is known.

## Escalate if
The rollback fails or is impossible (e.g. machines no longer boot).

## Do not
Do not push a "fix forward" under pressure when a rollback is available.
