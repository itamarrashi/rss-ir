"""Air conditioner over IR (SmartIR-format code file)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfTemperature
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from . import RssIrConfigEntry, RssIrRuntime
from . import codes as C
from .const import CONF_HUMIDITY_SENSOR, CONF_TEMP_SENSOR
from .entity import RssIrEntity

_LOGGER = logging.getLogger(__name__)

ATTR_LAST_ON_MODE = "last_on_mode"
_VALID_MODES = {m.value for m in HVACMode} - {HVACMode.OFF.value}


async def async_setup_entry(
    hass: HomeAssistant, entry: RssIrConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([RssIrClimate(entry.runtime_data)])


class RssIrClimate(RssIrEntity, ClimateEntity, RestoreEntity):
    _attr_name = None  # the device name ("מזגן חדר עבודה")
    _attr_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, runtime: RssIrRuntime) -> None:
        super().__init__(runtime, "climate")
        data = runtime.codes
        self._attr_min_temp = float(data.get("minTemperature", 16))
        self._attr_max_temp = float(data.get("maxTemperature", 30))
        self._attr_target_temperature_step = float(data.get("precision", 1))

        self._on_modes = [HVACMode(m) for m in data.get("operationModes", []) if m in _VALID_MODES]
        self._attr_hvac_modes = [HVACMode.OFF, *self._on_modes]
        self._attr_fan_modes = list(data.get("fanModes") or []) or None
        self._attr_swing_modes = list(data.get("swingModes") or []) or None

        features = (
            ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
        )
        if self._attr_fan_modes:
            features |= ClimateEntityFeature.FAN_MODE
        if self._attr_swing_modes:
            features |= ClimateEntityFeature.SWING_MODE
        self._attr_supported_features = features

        self._attr_hvac_mode = HVACMode.OFF
        self._attr_target_temperature = min(max(24.0, self._attr_min_temp), self._attr_max_temp)
        self._attr_fan_mode = self._attr_fan_modes[0] if self._attr_fan_modes else None
        self._attr_swing_mode = self._attr_swing_modes[0] if self._attr_swing_modes else None
        default_on = HVACMode.COOL if HVACMode.COOL in self._on_modes else (self._on_modes or [HVACMode.COOL])[0]
        self._last_on_mode: HVACMode = default_on

        self._temp_sensor = runtime.config.get(CONF_TEMP_SENSOR)
        self._humidity_sensor = runtime.config.get(CONF_HUMIDITY_SENSOR)

    # ------------------------------------------------------------------ state
    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {ATTR_LAST_ON_MODE: self._last_on_mode}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            if last.state in self._attr_hvac_modes:
                self._attr_hvac_mode = HVACMode(last.state)
            if (temp := last.attributes.get(ATTR_TEMPERATURE)) is not None:
                self._attr_target_temperature = float(temp)
            if self._attr_fan_modes and last.attributes.get("fan_mode") in self._attr_fan_modes:
                self._attr_fan_mode = last.attributes["fan_mode"]
            if self._attr_swing_modes and last.attributes.get("swing_mode") in self._attr_swing_modes:
                self._attr_swing_mode = last.attributes["swing_mode"]
            if last.attributes.get(ATTR_LAST_ON_MODE) in self._on_modes:
                self._last_on_mode = HVACMode(last.attributes[ATTR_LAST_ON_MODE])

        sensors = [s for s in (self._temp_sensor, self._humidity_sensor) if s]
        if sensors:
            self.async_on_remove(
                async_track_state_change_event(self.hass, sensors, self._async_sensor_changed)
            )
            self._read_sensors()

    @callback
    def _async_sensor_changed(self, event: Event[EventStateChangedData]) -> None:
        self._read_sensors()
        self.async_write_ha_state()

    def _read_sensors(self) -> None:
        self._attr_current_temperature = self._sensor_value(self._temp_sensor)
        self._attr_current_humidity = self._sensor_value(self._humidity_sensor)

    def _sensor_value(self, entity_id: str | None) -> float | None:
        if not entity_id or (state := self.hass.states.get(entity_id)) is None:
            return None
        if state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    # ---------------------------------------------------------------- control
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self._async_apply(mode=hvac_mode)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        await self._async_apply(
            mode=kwargs.get(ATTR_HVAC_MODE), temperature=kwargs.get(ATTR_TEMPERATURE)
        )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._async_apply(fan=fan_mode)

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        await self._async_apply(swing=swing_mode)

    async def async_turn_on(self) -> None:
        await self._async_apply(mode=self._last_on_mode)

    async def async_turn_off(self) -> None:
        await self._async_apply(mode=HVACMode.OFF)

    async def _async_apply(
        self,
        mode: HVACMode | None = None,
        temperature: float | None = None,
        fan: str | None = None,
        swing: str | None = None,
    ) -> None:
        """Compute the new state, transmit it, and only then commit it."""
        new_mode = HVACMode(mode) if mode is not None else self._attr_hvac_mode
        new_temp = float(temperature) if temperature is not None else self._attr_target_temperature
        new_temp = min(max(new_temp, self._attr_min_temp), self._attr_max_temp)
        new_fan = fan if fan is not None else self._attr_fan_mode
        new_swing = swing if swing is not None else self._attr_swing_mode
        commands = self.runtime.codes.get("commands", {})

        to_send: list[Any] = []
        if new_mode == HVACMode.OFF:
            # Re-send off only when asked to turn off; ignore setpoint changes while off.
            if mode is not None:
                if "off" not in commands:
                    raise HomeAssistantError("This code file has no 'off' command")
                to_send.append(commands["off"])
        else:
            if self._attr_hvac_mode == HVACMode.OFF and "on" in commands:
                to_send.append(commands["on"])
            try:
                to_send.append(
                    C.find_climate_command(self.runtime.codes, new_mode.value, new_fan, new_swing, new_temp)
                )
            except KeyError as err:
                raise HomeAssistantError(f"No IR code for this state: {err}") from err

        if to_send:
            await self.runtime.async_send(*to_send)

        self._attr_hvac_mode = new_mode
        self._attr_target_temperature = new_temp
        self._attr_fan_mode = new_fan
        self._attr_swing_mode = new_swing
        if new_mode != HVACMode.OFF:
            self._last_on_mode = new_mode
        self.async_write_ha_state()
