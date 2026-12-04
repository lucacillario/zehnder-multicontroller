"""Accepted writes update every platform while cloud confirmation catches up."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.zehnder_multicontroller.coordinator import RainmakerCoordinator
from custom_components.zehnder_multicontroller.climate import ZehnderClimate
from custom_components.zehnder_multicontroller.number import RainmakerParamNumber
from custom_components.zehnder_multicontroller.switch import RainmakerParamSwitch


@pytest.fixture
async def coord(hass):
    snapshot = json.loads(
        (Path(__file__).parent / "fixtures/rainmaker_nodes.json").read_text()
    )
    api = SimpleNamespace(
        is_connected=True,
        async_get_nodes=AsyncMock(return_value=snapshot),
        async_set_param=AsyncMock(),
    )
    coordinator = RainmakerCoordinator(hass, api)
    coordinator.async_set_updated_data(await coordinator._async_update_data())
    yield coordinator
    await coordinator.async_shutdown()


async def test_climate_and_number_share_immediate_value(coord):
    climate = ZehnderClimate(coord, "entry", "node_1", "Thermostat")
    number = RainmakerParamNumber(
        coord, "entry", "node_1", "Thermostat", "temp_setpoint"
    )
    listener = Mock()
    remove = coord.async_add_listener(listener)
    await climate.async_set_temperature(temperature=21)
    assert climate.native_target_temperature == number.native_value == 21
    listener.assert_called()
    # A stale response must not cause a jump back to the old value.
    coord.async_set_updated_data(await coord._async_update_data())
    assert climate.native_target_temperature == 21
    coord.api.async_get_nodes.return_value["node_details"][0]["params"]["multicontrol"][
        "temp_setpoint"
    ] = 21
    coord.async_set_updated_data(await coord._async_update_data())
    assert not coord._pending
    assert number.native_value == 21
    remove()


async def test_switch_and_fan_are_immediate(coord):
    switch = RainmakerParamSwitch(coord, "entry", "node_3", "VMC", "fan_automatic")
    await switch.async_turn_on()
    assert switch.is_on
    await switch.async_turn_off()
    assert not switch.is_on
    climate = ZehnderClimate(coord, "entry", "node_3", "VMC")
    await climate.async_set_fan_mode("3")
    assert climate.fan_mode == "3"


async def test_failed_command_does_not_publish(coord):
    before = coord.data["node_1"]["temp_setpoint"]["value"]
    coord.api.async_set_param.side_effect = RuntimeError("rejected")
    with pytest.raises(RuntimeError):
        await coord.async_write_param("node_1", "temp_setpoint", 24)
    assert coord.data["node_1"]["temp_setpoint"]["value"] == before
    assert not coord._pending


async def test_rapid_writes_and_read_already_in_flight(coord):
    started, finish = asyncio.Event(), asyncio.Event()
    original = coord.api.async_get_nodes.return_value

    async def delayed_read():
        started.set()
        await finish.wait()
        return original

    coord.api.async_get_nodes.side_effect = delayed_read
    task = asyncio.create_task(coord._async_update_data())
    await started.wait()
    await asyncio.gather(
        coord.async_write_param("node_1", "temp_setpoint", 20),
        coord.async_write_param("node_1", "temp_setpoint", 22),
    )
    finish.set()
    result = await task
    assert result["node_1"]["temp_setpoint"]["value"] == 22
    assert coord._pending[("node_1", "temp_setpoint")][0] == 22
    assert [call.args[2] for call in coord.api.async_set_param.await_args_list] == [
        20,
        22,
    ]


async def test_expiry_restores_reported_value_even_without_cloud(coord):
    before = coord.data["node_1"]["temp_setpoint"]["value"]
    await coord.async_write_param("node_1", "temp_setpoint", 25)
    coord.last_update_success = False
    with patch(
        "custom_components.zehnder_multicontroller.coordinator.monotonic",
        return_value=float("inf"),
    ):
        coord._expire_pending()
    assert coord.data["node_1"]["temp_setpoint"]["value"] == before
    assert not coord._pending
    assert not coord.last_update_success


async def test_shutdown_cancels_verification(coord):
    await coord.async_write_param("node_1", "temp_setpoint", 25)
    task = coord._verification_task
    await coord.async_shutdown()
    assert task.done()
    assert not coord._pending


async def test_verification_task_reads_without_resending(coord):
    await coord.async_write_param("node_1", "temp_setpoint", 25)
    coord.api.async_get_nodes.return_value["node_details"][0]["params"]["multicontrol"][
        "temp_setpoint"
    ] = 25
    with patch(
        "custom_components.zehnder_multicontroller.coordinator.asyncio.sleep",
        new=AsyncMock(),
    ):
        await coord._verification_task
    assert not coord._pending
    coord.api.async_set_param.assert_awaited_once()


@pytest.mark.parametrize("offline", [False, True])
async def test_expired_or_offline_read_drops_overlay(coord, offline):
    before = coord.data["node_1"]["temp_setpoint"]["value"]
    await coord.async_write_param("node_1", "temp_setpoint", 25)
    if offline:
        coord.api.async_get_nodes.return_value["node_details"][0]["status"][
            "connectivity"
        ]["connected"] = False
        result = await coord._async_update_data()
    else:
        with patch(
            "custom_components.zehnder_multicontroller.coordinator.monotonic",
            return_value=float("inf"),
        ):
            result = await coord._async_update_data()
    assert result["node_1"]["temp_setpoint"]["value"] == before
    assert not coord._pending


async def test_verification_timeout_keeps_unavailable_and_expires(coord):
    await coord.async_write_param("node_1", "temp_setpoint", 25)

    async def timeout_refresh():
        coord._pending[("node_1", "temp_setpoint")] = (25, 0)
        raise TimeoutError

    coord.async_refresh = timeout_refresh
    with patch(
        "custom_components.zehnder_multicontroller.coordinator.asyncio.sleep",
        new=AsyncMock(),
    ):
        await coord._verification_task
    assert not coord._pending
    assert not coord.last_update_success


async def test_verification_expires_before_request(coord):
    await coord.async_write_param("node_1", "temp_setpoint", 25)
    coord._pending[("node_1", "temp_setpoint")] = (25, 0)
    coord.async_refresh = AsyncMock()
    with patch(
        "custom_components.zehnder_multicontroller.coordinator.asyncio.sleep",
        new=AsyncMock(),
    ):
        await coord._verification_task
    coord.async_refresh.assert_not_awaited()
