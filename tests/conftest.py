"""Test fixtures for RSS IR."""

from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant, ServiceCall

BRIDGE = "rss_smart_remote_ab734c_send_raw_ir_command"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def ir_calls(hass: HomeAssistant) -> list[list[int]]:
    """A fake ESPHome IR bridge: records every raw frame it is asked to send."""
    calls: list[list[int]] = []

    async def _send(call: ServiceCall) -> None:
        calls.append(list(call.data["command"]))

    hass.services.async_register("esphome", BRIDGE, _send)
    return calls
