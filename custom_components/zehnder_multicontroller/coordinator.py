"""Data coordinator for Zehnder Multicontroller."""

from __future__ import annotations

import logging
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

    async def _ensure_connected(self):
        # Ensure API is connected
        if not getattr(self.api, "is_connected", False):
            _LOGGER.debug("API not connected, attempting reconnect")
            await self.api.async_connect()

    async def _async_update_data(self):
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
        return nodes_dict
