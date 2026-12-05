"""TV / projector / amplifier over IR (SmartIR-format media_player code file)."""

from __future__ import annotations

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import RssIrConfigEntry, RssIrRuntime
from .const import CONF_KIND
from .entity import RssIrEntity

_DEVICE_CLASS = {
    "tv": MediaPlayerDeviceClass.TV,
    "projector": MediaPlayerDeviceClass.TV,
    "amplifier": MediaPlayerDeviceClass.RECEIVER,
}
_ICON = {"projector": "mdi:projector", "amplifier": "mdi:amplifier"}


async def async_setup_entry(
    hass: HomeAssistant, entry: RssIrConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([RssIrMediaPlayer(entry.runtime_data)])


class RssIrMediaPlayer(RssIrEntity, MediaPlayerEntity, RestoreEntity):
    _attr_name = None

    def __init__(self, runtime: RssIrRuntime) -> None:
        super().__init__(runtime, "media_player")
        kind = runtime.config[CONF_KIND]
        self._attr_device_class = _DEVICE_CLASS.get(kind)
        self._attr_icon = _ICON.get(kind)
        self._commands = runtime.codes.get("commands", {})
        self._sources = self._commands.get("sources") or {}

        features = MediaPlayerEntityFeature(0)
        if "on" in self._commands:
            features |= MediaPlayerEntityFeature.TURN_ON
        if "off" in self._commands:
            features |= MediaPlayerEntityFeature.TURN_OFF
        if "volumeUp" in self._commands or "volumeDown" in self._commands:
            features |= MediaPlayerEntityFeature.VOLUME_STEP
        if "mute" in self._commands:
            features |= MediaPlayerEntityFeature.VOLUME_MUTE
        if "previousChannel" in self._commands:
            features |= MediaPlayerEntityFeature.PREVIOUS_TRACK
        if "nextChannel" in self._commands:
            features |= MediaPlayerEntityFeature.NEXT_TRACK
        if self._sources:
            features |= MediaPlayerEntityFeature.SELECT_SOURCE
            self._attr_source_list = list(self._sources)
        self._attr_supported_features = features
        self._attr_state = MediaPlayerState.OFF
        self._attr_is_volume_muted = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            if last.state in (MediaPlayerState.ON, MediaPlayerState.OFF):
                self._attr_state = MediaPlayerState(last.state)
            if last.attributes.get("source") in self._sources:
                self._attr_source = last.attributes["source"]

    async def _send(self, key: str) -> None:
        if key not in self._commands:
            raise HomeAssistantError(f"This device has no '{key}' IR code")
        await self.runtime.async_send(self._commands[key])

    async def async_turn_on(self) -> None:
        await self._send("on")
        self._attr_state = MediaPlayerState.ON
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        await self._send("off")
        self._attr_state = MediaPlayerState.OFF
        self.async_write_ha_state()

    async def async_volume_up(self) -> None:
        await self._send("volumeUp")

    async def async_volume_down(self) -> None:
        await self._send("volumeDown")

    async def async_mute_volume(self, mute: bool) -> None:
        await self._send("mute")  # IR mute is a toggle
        self._attr_is_volume_muted = mute
        self.async_write_ha_state()

    async def async_media_previous_track(self) -> None:
        await self._send("previousChannel")

    async def async_media_next_track(self) -> None:
        await self._send("nextChannel")

    async def async_select_source(self, source: str) -> None:
        if source not in self._sources:
            raise HomeAssistantError(f"Unknown source '{source}'")
        await self.runtime.async_send(self._sources[source])
        self._attr_source = source
        self._attr_state = MediaPlayerState.ON
        self.async_write_ha_state()
