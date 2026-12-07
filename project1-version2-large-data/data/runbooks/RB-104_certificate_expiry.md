# RB-104 — TLS Certificate Expired or Invalid

- **Domain:** DNS & Certificates
- **Typical severity:** P1 for public services, P2 for internal
- **Applies to:** Web servers, load balancers, APIs, VPN gateways, internal PKI
- **Owner team:** Security / Platform

## Symptoms
Browser "Your connection is not private", API clients fail with "certificate has expired"
or "unable to get local issuer certificate", some clients fail while others work.

## Triage steps
1. `openssl s_client -connect <host>:443 -servername <host> -showcerts`: check notAfter,
   subject, SANs and the full chain sent by the server.
2. If only some clients fail, suspect an incomplete chain or an expired root/intermediate in
   the client trust store (old Android, old OpenSSL, Java keystores, embedded devices).
3. Check every place the certificate is installed: load balancers, CDN, ingress, appliances.
4. Check the renewal automation logs (ACME/certbot, cert-manager, PKI).

## Common causes
Manual renewal forgotten, automation broken silently, renewed certificate not deployed to all
nodes, missing intermediate certificate, expired root in old client trust stores.

## Resolution
Issue and deploy a valid certificate with the full chain on every endpoint, reload services,
and verify from an external checker. For root expiry, update client CA bundles.

## Escalate if
A customer-facing service is down and no valid certificate can be issued within 30 minutes.

## Do not
Do not ask users to "click through" certificate warnings.
