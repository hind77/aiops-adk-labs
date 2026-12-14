# RB-002 — BGP Peer Down / BFD Session Down

- **Alarm family:** Routing
- **Typical severity:** MAJOR (CRITICAL if it is the last remaining peer to a site)
- **Applies to:** Edge and core routers running BGP, with or without BFD
- **Owner team:** Network Engineering (Routing)

## Symptoms
A BGP neighbour transitions out of the Established state. If BFD is configured, a
"BFD session down" event usually arrives a few seconds before the BGP alarm and is the
better indicator of the real failure time.

## Triage steps
1. Identify the peer IP and the remote AS from the alarm details.
2. Check if a redundant peer to the same site is still Established. If yes, the site is
   still reachable: severity stays MAJOR.
3. Run `show bgp summary` and `show bfd neighbors` on the local router.
4. Check the underlying interface for errors or flaps (see RB-003). A flapping link is the
   most common cause of BFD-triggered BGP resets.
5. If the interface is clean, check for a hold-timer expiry or a notification message in the
   router log (`show logging | include BGP`). A "hold time expired" usually points to packet
   loss or a congested control plane.
6. If the remote side is a carrier, open a ticket with the carrier including the timestamps
   of the BFD and BGP events.

## Do not
- Do not clear the BGP session manually during business hours without approval: it resets
  all routes learned from that peer.

## Closure
Close once the session has been Established for at least 30 minutes with no further BFD flaps.
