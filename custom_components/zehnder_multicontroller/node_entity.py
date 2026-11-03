"""Shared availability and device metadata for node entities."""

import math

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class RainmakerNodeEntity(CoordinatorEntity):
    """Keep entity identifiers stable while checking individual node health."""

    @property
    def available(self):
        metadata = getattr(self.coordinator, "node_metadata", {})
        return (
            super().available
            and self._node_id in self.coordinator.data
            and metadata.get(self._node_id, {}).get("connected") is not False
        )

    @property
    def device_info(self):
        info = (
            getattr(self.coordinator, "node_metadata", {})
            .get(self._node_id, {})
            .get("info", {})
        )
        return DeviceInfo(
            identifiers={(DOMAIN, f"{self._entry_id}_{self._node_id}")},
            name=self._node_name,
            manufacturer="Zehnder",
            model=info.get("model"),
            sw_version=info.get("fw_version"),
        )

    async def async_write_param(self, param, value):
        """Surface rejected writes to HA and refresh after accepted commands."""
        if not self.available:
            raise HomeAssistantError("The device is unavailable")
        meta = self.coordinator.data[self._node_id].get(param, {})
        if "write" not in meta.get("properties", []):
            raise HomeAssistantError("The parameter is not writable")
        dtype = meta.get("data_type")
        if dtype in ("int", "float"):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise HomeAssistantError("A finite numeric value is required")
            bounds = meta.get("bounds", {})
            if value < bounds.get("min", -math.inf) or value > bounds.get(
                "max", math.inf
            ):
                raise HomeAssistantError("Value is outside the supported range")
            if dtype == "int":
                if int(value) != value:
                    raise HomeAssistantError("An integer value is required")
                value = int(value)
            step = bounds.get("step")
            if step and not math.isclose(
                (value - bounds.get("min", 0)) / step,
                round((value - bounds.get("min", 0)) / step),
                abs_tol=1e-7,
            ):
                raise HomeAssistantError("Value does not match the supported step")
        try:
            await self.coordinator.api.async_set_param(self._node_id, param, value)
        except Exception as err:
            raise HomeAssistantError("RainMaker rejected the device command") from err
        await self.coordinator.async_request_refresh()
