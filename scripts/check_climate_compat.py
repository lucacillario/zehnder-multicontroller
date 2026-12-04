"""Check the native climate API without the version-pinned pytest HA plugin.

Run from the repository root with: python -m scripts.check_climate_compat
All commands use an in-memory coordinator; no device or cloud is contacted.
"""

import asyncio
from types import SimpleNamespace

from homeassistant.components.climate import ClimateEntity

from custom_components.zehnder_multicontroller.climate import ZehnderClimate


async def main():
    """Verify native properties, legacy aliases and immediate accepted writes."""
    coordinator = SimpleNamespace(
        last_update_success=True,
        data={
            "node": {
                "temp": {"value": 20.5},
                "temp_setpoint": {"value": 22, "properties": ["write"]},
            }
        },
    )

    async def write(node_id, param, value):
        coordinator.data[node_id][param]["value"] = value

    coordinator.async_write_param = write
    entity = ZehnderClimate(coordinator, "entry", "node", "Thermostat")
    assert entity.native_current_temperature == 20.5
    assert entity.native_target_temperature == 22
    assert entity.native_temperature_unit == "°C"
    native_api = hasattr(ClimateEntity, "native_current_temperature")
    for name in ("current_temperature", "target_temperature", "temperature_unit"):
        assert (name in ZehnderClimate.__dict__) is not native_api
    assert "_attr_temperature_unit" not in entity.__dict__
    await entity.async_set_temperature(temperature=23)
    assert entity.native_target_temperature == 23
    coordinator.data.clear()
    assert not entity.available
    assert entity.native_current_temperature is None
    assert entity.native_target_temperature is None
    print(f"Climate compatibility checks passed (native API: {native_api}).")


if __name__ == "__main__":
    asyncio.run(main())
