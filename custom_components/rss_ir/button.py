"""One button per IR command of a media device (every key in the code file)."""

from __future__ import annotations

import re

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RssIrConfigEntry, RssIrRuntime
from . import codes as C
from .entity import RssIrEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: RssIrConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    runtime = entry.runtime_data
    async_add_entities(
        RssIrButton(runtime, key, code) for key, code in C.flat_commands(runtime.codes).items()
    )


def _label(key: str) -> str:
    if key.startswith("source:"):
        return f"Source {key.split(':', 1)[1]}"
    # volumeUp -> Volume up
    words = re.sub(r"(?<!^)(?=[A-Z])", " ", key).lower()
    return words[:1].upper() + words[1:]


class RssIrButton(RssIrEntity, ButtonEntity):
    def __init__(self, runtime: RssIrRuntime, key: str, code) -> None:
        super().__init__(runtime, f"btn_{key}")
        self._code = code
        self._attr_name = _label(key)
        self._attr_icon = "mdi:remote"

    async def async_press(self) -> None:
        await self.runtime.async_send(self._code)
