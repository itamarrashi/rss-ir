"""Base entity for RSS IR."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from . import RssIrRuntime


class RssIrEntity(Entity):
    """An entity of one IR device. State is assumed (IR is one-way)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True

    def __init__(self, runtime: RssIrRuntime, key: str) -> None:
        self.runtime = runtime
        self._attr_unique_id = f"{runtime.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers=runtime.device_identifiers)
