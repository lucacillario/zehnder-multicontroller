"""Behavioral sensor metadata checks, replacing synthetic coverage execution."""

from types import SimpleNamespace

import pytest
from custom_components.zehnder_multicontroller.sensor import async_setup_entry


@pytest.mark.asyncio
async def test_measurement_metadata(DummyCoordinator):
    coordinator = DummyCoordinator(
        {
            "node": {
                "temp": {"value": 20, "data_type": "float", "properties": ["read"]},
                "humidity": {"value": 45, "data_type": "float", "properties": ["read"]},
                "alarm": {"value": 0, "data_type": "int", "properties": ["read"]},
            }
        }
    )
    hass = SimpleNamespace(
        data={"zehnder_multicontroller": {"entry": {"coordinator": coordinator}}}
    )
    added = []
    await async_setup_entry(
        hass,
        SimpleNamespace(entry_id="entry"),
        lambda entities, _: added.extend(entities),
    )
    entities = {entity._param: entity for entity in added}
    assert entities["humidity"].native_unit_of_measurement == "%"
    assert entities["humidity"].state_class == "measurement"
    assert entities["temp"].native_unit_of_measurement == "°C"
    assert entities["temp"].state_class == "measurement"
    assert entities["alarm"].state_class is None
