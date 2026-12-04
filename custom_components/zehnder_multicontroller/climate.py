"""Climate platform for Zehnder Multicontroller."""

from __future__ import annotations

import logging
from functools import cached_property
from typing import Any

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.climate import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN
from .node_entity import RainmakerNodeEntity

_LOGGER = logging.getLogger(__name__)

DEFAULT_FAN_NAMES = ["Away", "Low", "Medium", "High"]


class ZehnderClimate(RainmakerNodeEntity, ClimateEntity):
    # RainMaker reports Celsius; Home Assistant handles display conversion.
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    @property
    def native_temperature_unit(self) -> str:
        """Return the device unit, also on cores predating the native API."""
        return self._attr_native_temperature_unit

    def __init__(
        self,
        coordinator: DataUpdateCoordinator,
        entry_id: str,
        node_id: str,
        node_name: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._node_id = node_id
        self._node_name = node_name
        self._attr_name = node_name
        self._unique_id = f"{entry_id}_{node_id}_climate"

        # Initialize fan names based on fan_speed bounds
        self._fan_names = self._initialize_fan_names()

        _LOGGER.debug(
            "Creating ZehnderClimate for node %s with fan names: %s",
            node_id,
            self._fan_names,
        )

        self._attr_supported_features = self.get_supported_features()

    def _initialize_fan_names(self) -> list[str]:
        """Initialize fan mode names based on fan_speed bounds."""
        node_data = self.coordinator.data.get(self._node_id, {})

        if "fan_speed" not in node_data:
            return DEFAULT_FAN_NAMES

        bounds = node_data["fan_speed"].get("bounds", {})
        min_val = bounds.get("min", 0)
        max_val = bounds.get("max", 3)

        # Calculate number of levels
        num_levels = int(max_val - min_val) + 1

        # Check if default names match the number of levels
        if num_levels == len(DEFAULT_FAN_NAMES):
            return DEFAULT_FAN_NAMES

        # Generate numeric names if counts don't match
        return [str(i) for i in range(min_val, max_val + 1)]

    @cached_property
    def unique_id(self) -> str | None:
        return self._unique_id

    @cached_property
    def name(self) -> str | None:
        return self._attr_name

    @property
    def min_temp(self):
        return (
            self.coordinator.data.get(self._node_id, {})
            .get("temp_setpoint", {})
            .get("bounds", {})
            .get("min", 7)
        )

    @property
    def max_temp(self):
        return (
            self.coordinator.data.get(self._node_id, {})
            .get("temp_setpoint", {})
            .get("bounds", {})
            .get("max", 35)
        )

    @property
    def target_temperature_step(self):
        return (
            self.coordinator.data.get(self._node_id, {})
            .get("temp_setpoint", {})
            .get("bounds", {})
            .get("step", 0.1)
        )

    @property
    def native_current_temperature(self) -> float | None:
        node_data = self.coordinator.data.get(self._node_id, {})
        for param, meta in node_data.items():
            if param.lower() == "temp":
                return meta.get("value")
        return None

    @property
    def native_target_temperature(self) -> float | None:
        node_data = self.coordinator.data.get(self._node_id, {})
        for param, meta in node_data.items():
            if param.lower() == "temp_setpoint":
                return meta.get("value")
        return None

    # Only old cores need aliases. Defining these on Core 2026.11+ would
    # reintroduce the deprecated-property warnings this migration removes.
    if not hasattr(ClimateEntity, "native_current_temperature"):
        current_temperature = native_current_temperature
        target_temperature = native_target_temperature
        temperature_unit = native_temperature_unit

    @cached_property
    def hvac_modes(self) -> list[HVACMode]:
        if "radiant_enabled" not in self.coordinator.data.get(self._node_id, {}):
            return [HVACMode.AUTO]
        return [HVACMode.HEAT, HVACMode.COOL, HVACMode.OFF]

    @property
    def hvac_mode(self) -> HVACMode | None:
        node_data = self.coordinator.data.get(self._node_id, {})
        season = None
        if "radiant_enabled" not in node_data:
            return HVACMode.AUTO
        enabled = None
        for param, meta in node_data.items():
            if param.lower() == "season":
                season = meta.get("value")
            elif param.lower() == "radiant_enabled":
                enabled = meta.get("value")
        if not enabled:
            return HVACMode.OFF
        if season == 1:
            return HVACMode.HEAT
        if season == 2:
            return HVACMode.COOL
        return None

    def get_supported_features(self) -> ClimateEntityFeature:
        features_flag = ClimateEntityFeature(0)
        node_data = self.coordinator.data.get(self._node_id, {})

        has_temp_setpoint = "temp_setpoint" in node_data and "write" in node_data[
            "temp_setpoint"
        ].get("properties", [])
        if has_temp_setpoint:
            features_flag |= ClimateEntityFeature.TARGET_TEMPERATURE

        has_fan = "fan_speed" in node_data and "write" in node_data["fan_speed"].get(
            "properties", []
        )
        if has_fan:
            features_flag |= ClimateEntityFeature.FAN_MODE

        _LOGGER.debug(
            "ZehnderClimate(%s) params keys=%s -> features=%s",
            self._node_id,
            list(node_data.keys()),
            features_flag,
        )

        return features_flag

    def _handle_coordinator_update(self) -> None:
        try:
            # Recompute any derived attributes that depend on coordinator data
            # so they reflect runtime changes (e.g. fan_speed bounds -> names).
            self._fan_names = self._initialize_fan_names()
            self._attr_supported_features = self.get_supported_features()
        except Exception:  # pragma: no cover - defensive
            _LOGGER.exception(
                "Failed to update supported features for %s", self._node_id
            )
        super()._handle_coordinator_update()

    @property
    def fan_modes(self) -> list[str] | None:
        return self._fan_names

    @property
    def fan_mode(self) -> str | None:
        node_data = self.coordinator.data.get(self._node_id, {})
        if "fan_speed" not in node_data:
            return None
        val = node_data["fan_speed"].get("value")
        if val is None:
            return None
        level = int(val) - int(node_data["fan_speed"].get("bounds", {}).get("min", 0))

        if 0 <= level < len(self._fan_names):
            return self._fan_names[level]
        return None

    async def async_set_temperature(self, **kwargs: Any) -> None:
        temperature = kwargs.get("temperature")
        if temperature is None:
            return
        if not self.min_temp <= temperature <= self.max_temp:
            raise ValueError("Temperature is outside the supported range")
        await self.async_write_param("temp_setpoint", temperature)

    async def async_set_hvac_mode(self, hvac_mode: str) -> None:
        if hvac_mode not in self.hvac_modes:
            raise ValueError("Unsupported HVAC mode")
        if hvac_mode == HVACMode.AUTO:
            return
        try:
            if hvac_mode == HVACMode.OFF.value:
                await self.async_write_param("radiant_enabled", False)
            elif hvac_mode == HVACMode.HEAT.value:
                await self.async_write_param("season", 1)
                await self.async_write_param("radiant_enabled", True)
            elif hvac_mode == HVACMode.COOL.value:
                await self.async_write_param("season", 2)
                await self.async_write_param("radiant_enabled", True)
        except Exception as err:
            from homeassistant.exceptions import HomeAssistantError

            raise HomeAssistantError("Failed to set HVAC mode") from err

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        if fan_mode not in self._fan_names:
            raise ValueError("Unsupported fan mode")
        bounds = self.coordinator.data[self._node_id]["fan_speed"].get("bounds", {})
        level = self._fan_names.index(fan_mode) + int(bounds.get("min", 0))
        await self.async_write_param("fan_speed", level)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    _LOGGER.info("Setting up climate platform for entry %s", entry.entry_id)

    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if not entry_data:
        _LOGGER.error(
            "No entry data found for %s, aborting climate setup", entry.entry_id
        )
        return

    coordinator = entry_data["coordinator"]
    _LOGGER.debug("Coordinator data contains %d nodes", len(coordinator.data))

    entities: list[ZehnderClimate] = []

    for node_id, params in coordinator.data.items():
        _LOGGER.debug("Checking node %s for climate entity creation", node_id)
        _LOGGER.debug("Node %s params: %s", node_id, list(params.keys()))

        if "temp" not in params:
            _LOGGER.debug("Node %s does not have 'temp' parameter, skipping", node_id)
            continue

        node_name = params.get("Name", {}).get("value", node_id)
        _LOGGER.info(
            "Creating climate entity for node %s (name: %s)", node_id, node_name
        )
        entities.append(ZehnderClimate(coordinator, entry.entry_id, node_id, node_name))

    _LOGGER.info("Adding %d climate entities", len(entities))
    async_add_entities(entities, True)
    _LOGGER.info("Climate platform setup completed")
