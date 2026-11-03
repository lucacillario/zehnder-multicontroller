# Reliability release candidate: 0.2.5rc2

This fork preserves the `zehnder_multicontroller` domain, existing entity unique
IDs and device identifiers. It fixes fan-level mapping, individual-node
availability, command error reporting and client cleanup.

## Validation status

The local suite passes 113 tests with 98.83% statement coverage under Python
3.13 and Home Assistant 2026.1.2. Regression fixtures contain sanitized responses
from two thermostat nodes and one VMC node. Tests do not send device commands.
Static undefined-name checks and whitespace checks also pass.

Live restart/reload, application comparisons and hardware command checks remain
release gates before promoting this candidate to a stable release. Automated
tests do not establish physical device behavior.

Run the suite with `pytest tests --timeout=10` after installing
`requirements_test.txt` in a Python 3.13 virtual environment.

## Behavior

- Every accepted HA command immediately updates the shared coordinator state,
  including climate/number representations of the same setting. Rejected
  commands never publish an optimistic value. Commands are serialized.
- Read-back checks start after three seconds and continue for up to 30 seconds.
  Stale cloud responses cannot overwrite a pending value. Confirmation removes
  the overlay; expiry restores the latest reported value and logs a warning.
  Failed reads keep entities unavailable, and offline nodes lose their overlays.
  Verification only reads: it never repeats a device command. Tasks are cancelled
  on integration unload. The normal polling interval remains 120 seconds.

- Fan levels use the device's declared minimum: levels 1, 2 and 3 are sent as
  1, 2 and 3, rather than list indices 0, 1 and 2.
- Thermostat limits and temperature steps come from RainMaker metadata.
- Temperature and humidity sensors provide units and measurement statistics.
- A disconnected node is unavailable even if RainMaker retains its last values.
  A failed cloud refresh makes all entities unavailable. Missing connectivity
  metadata alone does not mark a node offline.
- The VMC climate entity is retained for compatibility. Its only HVAC mode is
  `auto`, meaning operation is managed by the controller. This does **not** mean
  `fan_automatic` is enabled. It does not send radiant on/off commands. Existing
  number and switch entities remain the controls for device-specific settings.
- Writable bounds are respected without modifying their metadata. Boost value
  zero may be reported by the device, but this release does not assume that zero
  is an accepted command outside its declared writable range.
- Downloadable diagnostics include the last full cloud response and redact
  known sensitive fields. Review proprietary fields before sharing the file.
- Alarms remain raw codes. No filter-life or airflow measurements are fabricated.

## Installation and verification

1. Back up Home Assistant and download the current integration version. Record
   the three devices and their entity IDs before replacing the files.
2. Install the fork under the existing `custom_components/zehnder_multicontroller`
   directory. Do not remove the integration entry, devices or entity registry.
   With HACS, switch the repository source; do not install both repositories for
   the same domain at once.
3. Restart Home Assistant. Confirm all existing entity IDs remain present and
   no duplicate devices or entities were created.
4. Compare the VMC climate fan mode against its `number.*_fan_speed` entity and
   the Zehnder app. Confirm firmware metadata and download diagnostics.
5. Reload the integration and verify the climate entities return. Observe at
   least several polling cycles (120 seconds each).
6. When convenient, test one fan change and one thermostat setpoint change,
   checking the app and restoring the original settings. Test individual-device
   offline behavior only during a planned network interruption.

## Rollback

Restore the previous integration files or reinstall the recorded upstream
version, then restart HA. Keep the existing config entry and entity registry.
For a broader problem, restore the pre-installation HA backup. No device firmware
or RainMaker configuration migration is required by this release.

## Deferred work

Schedule editing, local control, alarm-code decoding and replacing existing
number entities with select/fan entities require separate validation. The captured
Multi Controller firmware does not report supply/extract airflow or filter wear.
