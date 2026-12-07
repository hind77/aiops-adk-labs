# RB-115 — Data Center Power or Cooling Failure

- **Domain:** Facilities
- **Typical severity:** P1
- **Applies to:** Data centers, server rooms, network closets
- **Owner team:** Facilities + NOC

## Symptoms
UPS on battery, PDU or power-supply alarms, many devices going down in the same racks,
temperature and humidity alarms, servers throttling or shutting down on thermal limits.

## Triage steps
1. Check the BMS/DCIM: utility power, generator status, UPS load and remaining runtime.
2. Check temperatures per rack and CRAC/CRAH unit status.
3. Identify devices with a single power supply or on a single feed.
4. Prepare a controlled shutdown list (least critical first) if runtime or temperature runs out.

## Common causes
Utility outage with generator failing to start, UPS battery end of life, breaker trip,
cooling unit failure, blocked airflow after rack changes.

## Resolution
Restore power/cooling with facilities and vendors, shut down non-critical loads to save
runtime or heat, fail services over to another site, then restart in dependency order.

## Escalate if
UPS runtime below 15 minutes or room temperature above 32 °C (90 °F).

## Do not
Do not open rack doors to "cool" equipment: it breaks hot/cold aisle containment.
