# RB-108 — DDoS Attack / Abnormal Traffic Spike

- **Domain:** Security
- **Typical severity:** P1
- **Applies to:** Internet edge, public websites, DNS, APIs
- **Owner team:** Network Security

## Symptoms
Internet links saturated, firewall session table full, high latency, websites timing out,
traffic from many sources or one unusual protocol (UDP amplification, SYN flood, HTTP flood).

## Triage steps
1. Confirm it is an attack and not a legitimate spike (marketing event, release, bot crawl).
2. Characterise the traffic: volumetric (Gbps), protocol (pps), or application (requests/s);
   top source IPs, ASNs, countries, user agents, targeted URL.
3. Check upstream link utilisation and firewall/load balancer resource usage.
4. Activate the DDoS mitigation service (scrubbing, CDN, WAF rate limits).

## Common causes
Botnets (e.g. IoT botnets), amplification attacks (DNS, NTP, memcached), extortion campaigns,
competitor or activist attacks, misbehaving client retry loop.

## Resolution
Divert traffic to scrubbing, apply rate limiting and geo/ASN blocking, enable CDN caching,
request upstream blackholing of the attacked IP as a last resort.

## Escalate if
Always notify Security and management for a confirmed DDoS.

## Do not
Do not answer or pay ransom demands; keep the evidence.
