"""Data coordinator for Zehnder Multicontroller."""

from __future__ import annotations

import asyncio
import logging
from time import monotonic
from copy import deepcopy
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.helpers.update_coordinator import UpdateFailed

from .api import RainmakerAPI
from .const import DEFAULT_SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)


class RainmakerCoordinator(DataUpdateCoordinator):
    """Coordinator to fetch Rainmaker nodes and params."""

    def __init__(
        self, hass: HomeAssistant, api: RainmakerAPI, entry: object | None = None
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="zehnder_multicontroller",
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.api = api
        self.entry = entry
        self.raw_data = {}
        self.node_metadata = {}
        self._pending = {}
        self._reported_data = {}
        self._write_lock = asyncio.Lock()
        self._verification_task = None

    async def async_write_param(self, node_id, param, value):
        """Serialize commands and publish accepted values to all sibling entities."""
        async with self._write_lock:
            await self.api.async_set_param(node_id, param, value)
            self._pending[(node_id, param)] = (value, monotonic() + 30)
            data = deepcopy(self.data)
            data[node_id][param]["value"] = value
            self.async_set_updated_data(data)
            if self._verification_task is None or self._verification_task.done():
                self._verification_task = asyncio.create_task(self._async_verify())

    def _expire_pending(self):
        """Reconcile expired requests without inventing a successful cloud read."""
        expired = [
            key
            for key, (_, deadline) in self._pending.items()
            if monotonic() >= deadline
        ]
        if not expired:
            return
        data = deepcopy(self.data)
        for node_id, param in expired:
            del self._pending[(node_id, param)]
            if node_id in data and param in data[node_id]:
                data[node_id][param]["value"] = (
                    self._reported_data.get(node_id, {}).get(param, {}).get("value")
                )
            _LOGGER.warning(
                "Command for %s on node %s was not confirmed within 30 seconds",
                param,
                node_id,
            )
        self.data = data
        self.async_update_listeners()

    async def _async_verify(self):
        """Read back accepted writes; never retry a device command."""
        try:
            while self._pending:
                remaining = (
                    min(deadline for _, deadline in self._pending.values())
                    - monotonic()
                )
                await asyncio.sleep(max(0, min(3, remaining)))
                self._expire_pending()
                if not self._pending:
                    break
                try:
                    remaining = (
                        min(deadline for _, deadline in self._pending.values())
                        - monotonic()
                    )
                    async with asyncio.timeout(max(0.01, min(10, remaining))):
                        await self.async_refresh()
                except TimeoutError:
                    self.last_update_success = False
                    self.async_update_listeners()
                self._expire_pending()
        finally:
            self._verification_task = None

    async def async_shutdown(self):
        """Cancel read-back work when Home Assistant unloads the integration."""
        if self._verification_task is not None:
            self._verification_task.cancel()
            await asyncio.gather(self._verification_task, return_exceptions=True)
        self._pending.clear()
        await super().async_shutdown()

    async def _ensure_connected(self):
        # Ensure API is connected
        if not getattr(self.api, "is_connected", False):
            _LOGGER.debug("API not connected, attempting reconnect")
            await self.api.async_connect()

    async def _async_update_data(self):
        pending_at_start = dict(getattr(self, "_pending", {}))
        try:
            await self._ensure_connected()
            nodes = await self.api.async_get_nodes()
        except Exception as err:
            _LOGGER.error("Failed to fetch nodes: %s", err)
            raise UpdateFailed(f"Failed to fetch nodes: {err}") from err

        if "node_details" not in nodes:
            _LOGGER.error("API response missing node_details")
            raise UpdateFailed("API response not in the expected format")

        nodes_dict = {}
        metadata = {}
        for nd in nodes["node_details"]:
            try:
                node_id = nd["id"]
                # Select the named device rather than relying on array order.
                device = next(
                    device
                    for device in nd["config"]["devices"]
                    if device.get("name") == "multicontrol"
                )
                config_params_list = device["params"]
                param_vals = nd["params"]["multicontrol"]

                transformed_params = {}
                # Convert the params list to a dict keyed by param name
                for param_meta in config_params_list:
                    param_name = param_meta["name"]
                    transformed_params[param_name] = deepcopy(param_meta)
                    transformed_params[param_name]["value"] = param_vals.get(param_name)

                nodes_dict[node_id] = transformed_params
                metadata[node_id] = {
                    "info": deepcopy(nd["config"].get("info", {})),
                    "connected": nd.get("status", {})
                    .get("connectivity", {})
                    .get("connected"),
                }
                _LOGGER.debug(
                    "Processed node %s with %d params", node_id, len(transformed_params)
                )
            except (KeyError, IndexError, TypeError, StopIteration) as err:
                _LOGGER.warning(
                    "Failed to process node %s: %s", nd.get("id", "unknown"), err
                )
                continue
        if not nodes_dict:
            raise UpdateFailed("No valid nodes found in API response")
        self.raw_data = deepcopy(nodes)
        self.node_metadata = metadata
        self._reported_data = deepcopy(nodes_dict)
        for key, pending in list(getattr(self, "_pending", {}).items()):
            node_id, param = key
            value, deadline = pending
            reported = nodes_dict.get(node_id, {}).get(param)
            if reported is None or metadata.get(node_id, {}).get("connected") is False:
                del self._pending[key]
            elif pending_at_start.get(key) == pending and reported["value"] == value:
                del self._pending[key]
            elif monotonic() >= deadline:
                del self._pending[key]
                _LOGGER.warning(
                    "Command for %s on node %s was not confirmed within 30 seconds",
                    param,
                    node_id,
                )
            else:
                reported["value"] = value
        return nodes_dict
