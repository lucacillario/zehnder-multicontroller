"""Regression tests using the complete, sanitized Multi Controller payload."""

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from custom_components.zehnder_multicontroller.api import RainmakerAPI
from custom_components.zehnder_multicontroller.api import RainmakerError
from custom_components.zehnder_multicontroller.climate import async_setup_entry
from custom_components.zehnder_multicontroller.climate import ZehnderClimate
from custom_components.zehnder_multicontroller.coordinator import RainmakerCoordinator
from custom_components.zehnder_multicontroller.diagnostics import redact_nodes
from custom_components.zehnder_multicontroller.number import RainmakerParamNumber
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import UpdateFailed


@pytest.fixture
def snapshot():
    return json.loads(
        (Path(__file__).parent / "fixtures/rainmaker_nodes.json").read_text()
    )


@pytest_asyncio.fixture
async def coordinator(snapshot, hass):
    api = SimpleNamespace(
        is_connected=True,
        async_get_nodes=AsyncMock(return_value=snapshot),
        async_set_param=AsyncMock(),
    )
    coord = RainmakerCoordinator(hass, api)
    coord.data = await coord._async_update_data()
    coord.last_update_success = True
    coord.async_request_refresh = AsyncMock()
    yield coord
    await coord.async_shutdown()


@pytest.mark.asyncio
async def test_real_snapshot_and_device_metadata(coordinator):
    assert len(coordinator.data) == 3
    assert len(coordinator.data["node_3"]) == 20
    entity = ZehnderClimate(coordinator, "entry", "node_3", "VMC")
    assert entity.unique_id == "entry_node_3_climate"
    assert entity.device_info["identifiers"] == {
        ("zehnder_multicontroller", "entry_node_3")
    }
    assert entity.device_info["sw_version"] == "2.5.0"
    assert entity.min_temp == 14
    assert entity.max_temp == 26
    assert entity.target_temperature_step == 0.1
    assert entity.hvac_modes == ["auto"]
    assert entity.hvac_mode == "auto"
    with pytest.raises(ValueError):
        await entity.async_set_hvac_mode("heat")
    coordinator.api.async_set_param.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("level", [1, 2, 3])
async def test_vmc_fan_roundtrip(coordinator, level):
    coordinator.data["node_3"]["fan_speed"]["value"] = level
    entity = ZehnderClimate(coordinator, "entry", "node_3", "VMC")
    assert entity.fan_mode == str(level)
    await entity.async_set_fan_mode(str(level))
    coordinator.api.async_set_param.assert_awaited_once_with(
        "node_3", "fan_speed", level
    )


@pytest.mark.asyncio
async def test_offline_node_does_not_disable_other_nodes(coordinator):
    one = ZehnderClimate(coordinator, "entry", "node_1", "Thermostat")
    three = ZehnderClimate(coordinator, "entry", "node_3", "VMC")
    coordinator.node_metadata["node_3"]["connected"] = False
    assert one.available
    assert not three.available
    with pytest.raises(HomeAssistantError):
        await three.async_set_fan_mode("2")
    coordinator.last_update_success = False
    assert not one.available
    coordinator.api.async_set_param.assert_not_called()


@pytest.mark.asyncio
async def test_command_errors_and_bounds(coordinator):
    entity = ZehnderClimate(coordinator, "entry", "node_1", "Thermostat")
    with pytest.raises(ValueError):
        await entity.async_set_temperature(temperature=30)
    with pytest.raises(HomeAssistantError):
        await entity.async_set_temperature(temperature=19.15)
    coordinator.api.async_set_param.assert_not_called()
    coordinator.api.async_set_param.side_effect = RainmakerError("failed")
    with pytest.raises(HomeAssistantError):
        await entity.async_set_temperature(temperature=19)
    coordinator.async_request_refresh.assert_not_called()


@pytest.mark.asyncio
async def test_select_named_device_and_keep_metadata(snapshot, coordinator):
    snapshot["node_details"][0]["config"]["devices"].insert(
        0, {"name": "other", "params": []}
    )
    assert "temp" in (await coordinator._async_update_data())["node_1"]
    assert len(coordinator.raw_data["node_details"][0]["config"]["devices"]) == 2
    coordinator.api.async_get_nodes.side_effect = RuntimeError("offline")
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


@pytest.mark.asyncio
async def test_reload_adds_registered_climate_entities(hass, coordinator):
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "climate", "zehnder_multicontroller", "entry_node_1_climate"
    )
    hass.data["zehnder_multicontroller"] = {"entry": {"coordinator": coordinator}}
    added = []
    await async_setup_entry(
        hass,
        SimpleNamespace(entry_id="entry"),
        lambda entities, _: added.extend(entities),
    )
    assert len(added) == 3


def test_diagnostics_redaction(snapshot):
    node = snapshot["node_details"][0]
    node["id"] = node["node_id"] = "private-node"
    node["params"]["multicontrol"].update(
        {"Name": "Private room", "ip": "192.168.1.92"}
    )
    node["params"]["multicontrol"]["config"]["extra"] = '{"password":"secret-value"}'
    clean = redact_nodes(snapshot)
    encoded = json.dumps(clean)
    for secret in ("private-node", "Private room", "192.168.1.92", "secret-value"):
        assert secret not in encoded
    assert clean["node_details"][2]["params"]["multicontrol"]["fan_speed"] == 1
    assert clean["node_details"][2]["config"]["info"]["fw_version"] == "2.5.0"


@pytest.mark.asyncio
async def test_client_close_and_retry():
    api = RainmakerAPI(None, "https://example.invalid", "user", "password")
    client = SimpleNamespace(close=AsyncMock())
    api._client = client
    api._connected = True
    await api.async_close()
    client.close.assert_awaited_once()
    assert not api.is_connected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result", [None, {}, [], [{"node_id": "n", "status": "failure"}]]
)
async def test_unacknowledged_command_fails(result):
    api = RainmakerAPI(None, "https://example.invalid", "user", "password")
    api._connected = True
    api._client = SimpleNamespace(async_set_params=AsyncMock(return_value=result))
    with pytest.raises(RainmakerError):
        await api.async_set_param("n", "fan_speed", 2)


@pytest.mark.asyncio
async def test_bounds_are_not_modified(coordinator):
    bounds = {"min": 20, "max": 30, "step": 0.5}
    before = deepcopy(bounds)
    entity = RainmakerParamNumber(
        coordinator, "entry", "node_1", "Thermostat", "temp_setpoint", bounds
    )
    assert bounds == before
    assert entity.native_min_value == 20


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), "2", 0, 4, 1.5])
async def test_invalid_numeric_commands_do_not_reach_api(coordinator, value):
    entity = ZehnderClimate(coordinator, "entry", "node_3", "VMC")
    with pytest.raises(HomeAssistantError):
        await entity.async_write_param("fan_speed", value)
    coordinator.api.async_set_param.assert_not_awaited()


async def test_read_only_parameter_cannot_be_written(coordinator):
    entity = ZehnderClimate(coordinator, "entry", "node_3", "VMC")
    with pytest.raises(HomeAssistantError, match="not writable"):
        await entity.async_write_param("temp", 20)
    coordinator.api.async_set_param.assert_not_awaited()


async def test_missing_node_properties_and_celsius(coordinator):
    entity = ZehnderClimate(coordinator, "entry", "node_1", "Thermostat")
    assert entity.native_temperature_unit == "°C"
    del coordinator.data["node_1"]
    assert not entity.available
    assert entity.native_current_temperature is None
    assert entity.native_target_temperature is None
    assert entity.min_temp == 7
    assert entity.max_temp == 35
    assert entity.target_temperature_step == 0.1


async def test_vmc_auto_is_not_a_radiant_command(coordinator):
    entity = ZehnderClimate(coordinator, "entry", "node_3", "VMC")
    await entity.async_set_hvac_mode("auto")
    coordinator.api.async_set_param.assert_not_awaited()


async def test_diagnostics_export_excludes_entry_credentials(coordinator):
    from custom_components.zehnder_multicontroller.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    hass = SimpleNamespace(
        data={"zehnder_multicontroller": {"entry": {"coordinator": coordinator}}}
    )
    entry = SimpleNamespace(entry_id="entry", data={"password": "never-export-this"})
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["cloud_update_success"] is True
    assert len(result["nodes"]["node_details"]) == 3
    assert "never-export-this" not in json.dumps(result)


def test_diagnostics_tolerates_non_json_strings():
    assert redact_nodes({"extra": "{invalid-json"}) == {"extra": "{invalid-json"}
