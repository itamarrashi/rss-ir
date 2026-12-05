"""RSS IR: control IR devices (AC, TV, projector, amplifier) through ESPHome IR bridges.

Every IR device is one config entry, added and changed from the UI. The ESPHome
bridge only needs the `send_raw_ir_command` action (command: int[]); all codes
live in Home Assistant.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import device_registry as dr

from . import codes as C
from .const import (
    CONF_AREA,
    CONF_BRIDGE,
    CONF_CODE,
    CONF_KIND,
    DOMAIN,
    ESPHOME_DOMAIN,
    INTER_COMMAND_DELAY,
    SEQUENCE_DELAY,
    KIND_TO_TYPE,
    TYPE_CLIMATE,
)
from .library import CodeLoadError, async_load_code_file

_LOGGER = logging.getLogger(__name__)


@dataclass
class RssIrRuntime:
    """Everything the entities of one IR device need."""

    hass: HomeAssistant
    entry: ConfigEntry
    config: dict[str, Any]
    dev_type: str
    codes: dict
    _lock: asyncio.Lock = field(init=False)

    def __post_init__(self) -> None:
        # One lock per bridge: frames to the same bridge never overlap.
        locks = self.hass.data.setdefault(DOMAIN, {}).setdefault("locks", {})
        self._lock = locks.setdefault(self.bridge, asyncio.Lock())

    @property
    def bridge(self) -> str:
        return self.config[CONF_BRIDGE]

    @property
    def device_identifiers(self) -> set[tuple[str, str]]:
        return {(DOMAIN, self.entry.entry_id)}

    async def async_send(self, *codes: Any) -> None:
        """Decode and transmit one or more codes (in order) through the bridge."""
        frames: list[tuple[float, list[int]]] = []  # (pause before, timings)
        for code in codes:
            for n, press in enumerate(C.expand_sequence(code)):
                try:
                    frame = C.decode_command(press, self.codes)
                except C.UnsupportedCode as err:
                    raise HomeAssistantError(f"Can't decode IR code: {err}") from err
                frames.append((SEQUENCE_DELAY if n else INTER_COMMAND_DELAY, frame))
        if not self.hass.services.has_service(ESPHOME_DOMAIN, self.bridge):
            raise HomeAssistantError(
                f"IR bridge action esphome.{self.bridge} not found - is the bridge online?"
            )
        async with self._lock:
            for n, (pause, frame) in enumerate(frames):
                if n:
                    await asyncio.sleep(pause)
                await self.hass.services.async_call(
                    ESPHOME_DOMAIN, self.bridge, {"command": frame}, blocking=True
                )


type RssIrConfigEntry = ConfigEntry[RssIrRuntime]


def effective_config(entry: ConfigEntry) -> dict[str, Any]:
    return {**entry.data, **entry.options}


def platforms_for(dev_type: str) -> list[Platform]:
    if dev_type == TYPE_CLIMATE:
        return [Platform.CLIMATE]
    return [Platform.MEDIA_PLAYER, Platform.BUTTON]


async def async_setup_entry(hass: HomeAssistant, entry: RssIrConfigEntry) -> bool:
    config = effective_config(entry)
    dev_type = KIND_TO_TYPE[config[CONF_KIND]]
    try:
        codes = await async_load_code_file(hass, config[CONF_CODE], dev_type)
    except CodeLoadError as err:
        raise ConfigEntryNotReady(str(err)) from err

    runtime = RssIrRuntime(hass, entry, config, dev_type, codes)
    entry.runtime_data = runtime

    # The device is what places the entities in a room (area).
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers=runtime.device_identifiers,
        name=entry.title,
        manufacturer=codes.get("manufacturer"),
        model=", ".join(str(m) for m in codes.get("supportedModels", [])) or None,
    )
    if config.get(CONF_AREA) and device.area_id is None:
        dev_reg.async_update_device(device.id, area_id=config[CONF_AREA])

    await hass.config_entries.async_forward_entry_setups(entry, platforms_for(dev_type))
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: RssIrConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: RssIrConfigEntry) -> bool:
    dev_type = KIND_TO_TYPE[effective_config(entry)[CONF_KIND]]
    return await hass.config_entries.async_unload_platforms(entry, platforms_for(dev_type))
