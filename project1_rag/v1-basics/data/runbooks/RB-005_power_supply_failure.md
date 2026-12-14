# RB-005 — Power Supply Failure

- **Alarm family:** Environmental / Hardware
- **Typical severity:** MAJOR when redundant PSU is still up, CRITICAL when no redundancy left
- **Applies to:** Chassis and stackable devices with redundant power supplies
- **Owner team:** Field Services

## Symptoms
Environmental trap or polled entity-sensor status reports a power supply in a failed or
"not present" state.

## Triage steps
1. Confirm which PSU slot failed: `show environment power` (or `show environment all`).
2. Check whether the second PSU is OK. If yes, the device is running without redundancy:
   severity MAJOR, schedule a replacement within 24 hours.
3. Check whether other devices in the same rack reported power alarms at the same time.
   Several devices at once points to a PDU or circuit problem, not the PSU itself.
4. Open an RMA/hardware ticket with the serial number of the device.

## Do not
- Do not reload the device to "clear" a PSU alarm: it removes the remaining power path risk
  assessment and can cause an outage.

## Closure
Close after the replacement PSU reports OK and the alarm clears on its own.
