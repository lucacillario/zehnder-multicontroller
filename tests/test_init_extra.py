"""Integration lifecycle regression tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from custom_components.zehnder_multicontroller import async_setup_entry
from custom_components.zehnder_multicontroller import async_unload_entry
from custom_components.zehnder_multicontroller.const import DOMAIN
from homeassistant.exceptions import ConfigEntryNotReady


@pytest.mark.asyncio
async def test_failed_unload_preserves_runtime():
    api = SimpleNamespace(async_close=AsyncMock())
    runtime = {"api": api}
    hass = SimpleNamespace(
        data={DOMAIN: {"entry": runtime}},
        config_entries=SimpleNamespace(
            async_unload_platforms=AsyncMock(return_value=False)
        ),
    )
    assert not await async_unload_entry(hass, SimpleNamespace(entry_id="entry"))
    assert hass.data[DOMAIN]["entry"] is runtime
    api.async_close.assert_not_awaited()


@pytest.mark.asyncio
async def test_setup_login_failure_closes_client(monkeypatch):
    api = SimpleNamespace(
        async_connect=AsyncMock(side_effect=RuntimeError("network")),
        async_close=AsyncMock(),
    )
    monkeypatch.setattr(
        "custom_components.zehnder_multicontroller.api.RainmakerAPI", lambda *args: api
    )
    hass = SimpleNamespace(data={})
    with pytest.raises(ConfigEntryNotReady):
        await async_setup_entry(hass, SimpleNamespace(entry_id="entry", data={}))
    api.async_close.assert_awaited_once()
    assert DOMAIN not in hass.data


async def test_initial_refresh_failure_closes_client(monkeypatch):
    api = SimpleNamespace(async_connect=AsyncMock(), async_close=AsyncMock())
    coordinator = SimpleNamespace(
        async_config_entry_first_refresh=AsyncMock(side_effect=ConfigEntryNotReady)
    )
    monkeypatch.setattr(
        "custom_components.zehnder_multicontroller.api.RainmakerAPI", lambda *args: api
    )
    monkeypatch.setattr(
        "custom_components.zehnder_multicontroller.coordinator.RainmakerCoordinator",
        lambda *args: coordinator,
    )
    hass = SimpleNamespace(data={})
    with pytest.raises(ConfigEntryNotReady):
        await async_setup_entry(hass, SimpleNamespace(entry_id="entry", data={}))
    api.async_close.assert_awaited_once()
    assert DOMAIN not in hass.data
