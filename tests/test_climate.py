"""Unit tests for climate platform behavior."""

from __future__ import annotations

import importlib.util

import pytest
from homeassistant.components.climate import ClimateEntity
from custom_components.zehnder_multicontroller import climate as climate_module
from custom_components.zehnder_multicontroller.climate import DEFAULT_FAN_NAMES
from custom_components.zehnder_multicontroller.climate import ZehnderClimate


@pytest.mark.parametrize("native_api", [False, True])
async def test_native_temperature_api(DummyCoordinator, monkeypatch, native_api):
    """Exercise both class-definition paths without reloading the live module."""
    if native_api:
        monkeypatch.setattr(
            ClimateEntity,
            "native_current_temperature",
            property(lambda self: None),
            raising=False,
        )
    else:
        monkeypatch.delattr(ClimateEntity, "native_current_temperature", raising=False)
    spec = importlib.util.spec_from_file_location(
        "custom_components.zehnder_multicontroller._climate_compat_test",
        climate_module.__file__,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cls = module.ZehnderClimate
    coord = DummyCoordinator(
        {"n1": {"temp": {"value": 20.5}, "temp_setpoint": {"value": 22}}}
    )
    entity = cls(coord, "entry", "n1", "Thermostat")
    assert entity.native_current_temperature == 20.5
    assert entity.native_target_temperature == 22
    assert entity.native_temperature_unit == "°C"
    for name in ("current_temperature", "target_temperature", "temperature_unit"):
        assert (name in cls.__dict__) is not native_api
    assert "_attr_temperature_unit" not in entity.__dict__
    coord.data["n1"]["temp_setpoint"]["value"] = 23
    assert entity.native_target_temperature == 23
    coord.data.clear()
    assert entity.native_current_temperature is None
    assert entity.native_target_temperature is None


def test_initialize_fan_names_default(DummyCoordinator):
    data = {"n1": {"Name": {"value": "Node One"}}}
    coord = DummyCoordinator(data)

    ent = ZehnderClimate(coord, "entry1", "n1", "Node One")
    assert ent.fan_modes == DEFAULT_FAN_NAMES


def test_initialize_fan_names_bounds(DummyCoordinator):
    data = {
        "n1": {
            "Name": {"value": "Node One"},
            "fan_speed": {"bounds": {"min": 1, "max": 3}},
        }
    }
    coord = DummyCoordinator(data)

    ent = ZehnderClimate(coord, "entry1", "n1", "Node One")
    assert ent.fan_modes == ["1", "2", "3"]


@pytest.mark.asyncio
async def test_temperature_and_modes_and_setters(DummyCoordinator, DummyAPI):
    data = {
        "n1": {
            "Name": {"value": "Node One"},
            "temp": {"value": 21.5},
            "temp_setpoint": {"value": 22.0, "properties": ["write"]},
            "fan_speed": {
                "value": 2,
                "properties": ["write"],
                "bounds": {"min": 0, "max": 3},
            },
            "season": {"value": 1, "properties": ["write"]},
            "radiant_enabled": {"value": True, "properties": ["write"]},
        }
    }

    coord = DummyCoordinator(data)
    api = DummyAPI()
    coord.api = api

    ent = ZehnderClimate(coord, "entry1", "n1", "Node One")

    assert ent.native_current_temperature == 21.5
    assert ent.native_target_temperature == 22.0
    # supports target temperature and fan mode
    features = ent.get_supported_features()
    assert features

    # hvac_mode from season and radiant_enabled
    assert ent.hvac_mode is not None

    # async setters should call API and request refresh
    await ent.async_set_temperature(temperature=24.0)
    api.async_set_param.assert_any_call("n1", "temp_setpoint", 24.0)
    coord.async_request_refresh.assert_awaited()

    await ent.async_set_hvac_mode("off")
    await ent.async_set_hvac_mode("heat")
    await ent.async_set_hvac_mode("cool")
    # should have set season/radiant and requested refresh multiple times
    coord.async_request_refresh.assert_awaited()

    # set fan mode to an invalid value should not call API
    with pytest.raises(ValueError):
        await ent.async_set_fan_mode("invalid")
    # set to a valid fan mode
    valid = ent.fan_modes[0]
    await ent.async_set_fan_mode(valid)
    coord.async_request_refresh.assert_awaited()
