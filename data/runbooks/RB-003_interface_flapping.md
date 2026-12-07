# RB-003 — Interface Flapping / Bad Link Detected

- **Alarm family:** Physical / Link
- **Typical severity:** MAJOR
- **Applies to:** Switch and router interfaces, especially uplinks and trunk ports
- **Owner team:** NOC Level 1, escalate to Field Services for physical work

## Symptoms
Repeated link up/down traps for the same port within a short time, or a "BAD LINK DETECTED"
alarm. Higher-layer alarms (BFD, BGP, OSPF adjacency) often follow.

## Triage steps
1. Count the flaps: more than 5 transitions in 10 minutes confirms flapping.
2. Check error counters: `show interface <port>` — look at CRC errors, input errors and
   runts. Rising CRC errors indicate a physical layer problem (cable, optic, patch panel).
3. For fiber ports, check optic light levels: `show interface <port> transceiver detail`.
   Receive power below the optic's low-alarm threshold means a dirty or failing fiber/optic.
4. If errors are clean, check for a duplex or speed mismatch with the neighbour.
5. If the port carries a redundant uplink, it is acceptable to administratively shut it to
   stabilise routing while field services investigates — get approval from the shift lead.

## Escalation
Dispatch field services when CRC errors keep increasing or light levels are out of range.

## Closure
Close after 60 minutes with no flaps and stable error counters.
