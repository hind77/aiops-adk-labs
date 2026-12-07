# RB-103 — DNS Resolution Failure

- **Domain:** DNS & Certificates
- **Typical severity:** P1 (DNS failure looks like "everything is down")
- **Applies to:** Internal resolvers, authoritative DNS, managed DNS providers, domain registrars
- **Owner team:** Network Services

## Symptoms
"Host not found" / NXDOMAIN / SERVFAIL errors, applications time out on name resolution,
websites unreachable by name but reachable by IP.

## Triage steps
1. Test from several places: `nslookup <name> <resolver>`, `dig +trace <name>`.
2. Separate the layers: is it the client resolver, the recursive resolver, or the
   authoritative servers? Does `dig @<authoritative> <name>` answer?
3. Check the resolver health: service running, forwarders reachable, cache, CPU.
4. Check the domain at the registrar: expiry date, name server (NS) delegation, DNSSEC status.
5. Check for a recent zone change and the record TTLs.

## Common causes
Recursive resolver down or overloaded, forwarders unreachable, bad zone change, expired
domain, DNSSEC signature expired or key rollover error, DDoS on the DNS provider,
authoritative servers withdrawn from the network.

## Resolution
Restore or fail over the resolver, roll back the zone change, renew the domain, fix DNSSEC.
For a provider outage, switch NS to a secondary provider (only works if it was set up before).

## Escalate if
Public authoritative DNS is failing, or the domain or DNSSEC is in error.

## Do not
Do not lower TTLs during the incident expecting a fast effect: caches keep the old TTL.
