# RB-006 — Alarm Storms and Maintenance Mode

- **Alarm family:** Monitoring hygiene
- **Typical severity:** n/a (process runbook)
- **Applies to:** Monitoring platform operators
- **Owner team:** Monitoring Engineering

## When to use
- More than 50 new alarms in 5 minutes from the same site or the same upstream device.
- Planned maintenance windows (changes, migrations, firmware upgrades).

## Steps during an alarm storm
1. Find the common upstream device. Fault isolation usually marks it as the root cause and
   suppresses the downstream alarms — work the root-cause alarm first.
2. If fault isolation did not suppress correctly, check the topology: a missing link in the
   model breaks suppression.
3. Do not acknowledge downstream alarms one by one. Fix the root cause or put the affected
   container in maintenance.

## Maintenance mode
1. Put only the devices listed in the change ticket into maintenance mode — never a whole
   region "to be safe".
2. Add the change number in the device notes.
3. Remove maintenance mode at the end of the window and verify that no alarm remains hidden.

## Event rules and syslog watchers
- Prefer an event rule (event pair, counter or frequency rule) over manual suppression when
  a known noisy event repeats: for example, raise an alarm only if a link-down is not followed
  by a link-up within 2 minutes.
- Syslog watchers should match on a stable message ID, not on free text that can change
  between firmware versions.
