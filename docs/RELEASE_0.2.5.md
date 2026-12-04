# 0.2.5 — Stable reliability and Home Assistant climate compatibility

- Promote the user-validated rc2 behavior to a stable release.
- Use native climate temperature properties on Home Assistant 2026.11+,
  removing the deprecations scheduled for removal in 2027.11.
- Preserve compatibility aliases on older Home Assistant versions.
- Retain immediate feedback for accepted writes and cloud read-back verification.
- Keep entity IDs, device IDs, service arguments and configuration unchanged.
- Update the test environment to Python 3.14.

Validation: 115 tests passed on Core 2026.10.4 with 98.84% coverage; a targeted
native climate compatibility check passed on Core 2026.12.0. The published
pytest HA plugin currently prevents running the full suite on Core 2026.12.0.

Restart Home Assistant after installing. Do not delete or re-add the integration.
If needed, reinstall v0.2.5rc2 and restart; no configuration migration is involved.
