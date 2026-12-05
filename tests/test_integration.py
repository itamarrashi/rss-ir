"""End-to-end: add devices through the UI flow, control them, change them - all without YAML."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant import config_entries
from homeassistant.components.climate import HVACMode
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

from custom_components.rss_ir import codes as C
from custom_components.rss_ir.const import DOMAIN

from .conftest import BRIDGE

LOCAL_1344 = "local:climate/rss_1344_esphome"
TV_CODES = {
    "manufacturer": "TestBrand",
    "supportedModels": ["Beamer 1"],
    "commandsEncoding": "Raw",
    "supportedController": "ESPHome",
    "commands": {
        "on": [9000, -4500, 560],
        "off": [9000, -4500, 561],
        "volumeUp": [9000, -4500, 562],
        "mute": [9000, -4500, 563],
        "sources": {"HDMI 1": [9000, -4500, 564]},
        "menu": [9000, -4500, 565],
    },
}


async def _add(hass: HomeAssistant, kind: str, name: str, area_id: str, brand: str, code: str, extra=None):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"kind": kind, "bridge": BRIDGE})
    assert result["step_id"] == "details"
    details = {"name": name, "brand": brand}
    if area_id:
        details["area_id"] = area_id
    result = await hass.config_entries.flow.async_configure(result["flow_id"], details)
    assert result["step_id"] == "model"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": code, **(extra or {})})
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result["result"]


async def test_no_bridge_aborts(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "no_bridges"


async def test_ac_in_room(hass: HomeAssistant, ir_calls) -> None:
    study = ar.async_get(hass).async_create("חדר עבודה")
    hass.states.async_set("sensor.study_temp", "26.5", {"device_class": "temperature"})

    entry = await _add(
        hass, "ac", "מזגן חדר עבודה", study.id, "Tadiran", LOCAL_1344, {"temperature_sensor": "sensor.study_temp"}
    )

    # Device sits in the room -> shows on that room's dashboard.
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    assert device.area_id == study.id
    entity_id = er.async_get(hass).async_get_entity_id("climate", DOMAIN, f"{entry.entry_id}_climate")
    state = hass.states.get(entity_id)
    assert state.state == "off"
    assert state.attributes["current_temperature"] == 26.5

    # Cool 24 -> the exact code from the file goes out through the bridge.
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": entity_id, "temperature": 24, "hvac_mode": "cool"}, blocking=True
    )
    data = entry.runtime_data.codes
    expected = C.decode_command(data["commands"]["cool"]["auto"]["static"]["24"], data)
    assert ir_calls[-1] == expected
    assert hass.states.get(entity_id).state == HVACMode.COOL

    # Change fan while on -> retransmits.
    await hass.services.async_call("climate", "set_fan_mode", {"entity_id": entity_id, "fan_mode": "high"}, blocking=True)
    assert ir_calls[-1] == C.decode_command(data["commands"]["cool"]["high"]["static"]["24"], data)

    await hass.services.async_call("climate", "turn_off", {"entity_id": entity_id}, blocking=True)
    assert ir_calls[-1] == C.decode_command(data["commands"]["off"], data)
    sent = len(ir_calls)
    # Setpoint change while off is remembered, not transmitted.
    await hass.services.async_call("climate", "set_temperature", {"entity_id": entity_id, "temperature": 22}, blocking=True)
    assert len(ir_calls) == sent
    # turn_on returns to the last mode with the new setpoint.
    await hass.services.async_call("climate", "turn_on", {"entity_id": entity_id}, blocking=True)
    assert ir_calls[-1] == C.decode_command(data["commands"]["cool"]["high"]["static"]["22"], data)


async def test_projector_in_room_and_reconfigure(hass: HomeAssistant, ir_calls) -> None:
    areas = ar.async_get(hass)
    study, living = areas.async_create("חדר עבודה"), areas.async_create("סלון")
    local = Path(hass.config.path("rss_ir_codes", "local", "media_player"))
    local.mkdir(parents=True, exist_ok=True)
    (local / "test_beamer.json").write_text(json.dumps(TV_CODES), encoding="utf-8")

    entry = await _add(hass, "projector", "מקרן", study.id, "TestBrand", "local:media_player/test_beamer")
    ent_reg = er.async_get(hass)
    player = ent_reg.async_get_entity_id("media_player", DOMAIN, f"{entry.entry_id}_media_player")

    await hass.services.async_call("media_player", "turn_on", {"entity_id": player}, blocking=True)
    assert ir_calls[-1] == [9000, -4500, 560]
    assert hass.states.get(player).state == "on"
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": player, "source": "HDMI 1"}, blocking=True
    )
    assert ir_calls[-1] == [9000, -4500, 564]

    # Every command in the file is also a button (e.g. "menu").
    menu = ent_reg.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_btn_menu")
    await hass.services.async_call("button", "press", {"entity_id": menu}, blocking=True)
    assert ir_calls[-1] == [9000, -4500, 565]

    # "Configure": move it to the living room - from the UI, no YAML, no restart.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"bridge": BRIDGE})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"area_id": living.id, "brand": "TestBrand"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"code": "local:media_player/test_beamer"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    assert device.area_id == living.id
    assert hass.states.get(player) is not None


async def test_bundled_optoma_projector(hass: HomeAssistant, ir_calls) -> None:
    """Optoma HD141X ships with the integration: pick it from the list, no files to copy."""
    from custom_components.rss_ir.library import async_get_catalog, models_for_brand

    catalog = await async_get_catalog(hass, "media_player")
    refs = [m["value"] for m in models_for_brand(catalog, "Optoma")]
    assert "local:media_player/optoma_hd141x" in refs

    entry = await _add(hass, "projector", "מקרן", None, "Optoma", "local:media_player/optoma_hd141x")
    ent_reg = er.async_get(hass)
    player = ent_reg.async_get_entity_id("media_player", DOMAIN, f"{entry.entry_id}_media_player")

    await hass.services.async_call("media_player", "turn_on", {"entity_id": player}, blocking=True)
    assert ir_calls[-1] == C.decode_nec("32CD02")
    sent = len(ir_calls)
    # Optoma asks "power off?" - the file sends off + confirm.
    await hass.services.async_call("media_player", "turn_off", {"entity_id": player}, blocking=True)
    assert ir_calls[sent:] == [C.decode_nec("32CD2E")] * 2
    await hass.services.async_call(
        "media_player", "select_source", {"entity_id": player, "source": "HDMI 2"}, blocking=True
    )
    assert ir_calls[-1] == C.decode_nec("32CD30")
    assert ent_reg.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_btn_keystone")


async def test_edited_code_file_applies_on_reload(hass: HomeAssistant, ir_calls) -> None:
    """Edit a local code file -> 'Reload' the device -> new code is sent. No HA restart."""
    local = Path(hass.config.path("rss_ir_codes", "local", "media_player"))
    local.mkdir(parents=True, exist_ok=True)
    path = local / "test_amp.json"
    path.write_text(json.dumps({**TV_CODES, "manufacturer": "AmpBrand"}), encoding="utf-8")
    entry = await _add(hass, "amplifier", "מגבר", None, "AmpBrand", "local:media_player/test_amp")
    player = er.async_get(hass).async_get_entity_id("media_player", DOMAIN, f"{entry.entry_id}_media_player")

    edited = {**TV_CODES, "manufacturer": "AmpBrand", "commands": {**TV_CODES["commands"], "on": [9000, -4500, 999]}}
    path.write_text(json.dumps(edited), encoding="utf-8")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call("media_player", "turn_on", {"entity_id": player}, blocking=True)
    assert ir_calls[-1] == [9000, -4500, 999]
    path.unlink()


async def test_smartir_model_downloaded_and_cached(hass: HomeAssistant, ir_calls, aioclient_mock) -> None:
    import base64

    from custom_components.rss_ir.library import _read_json, _INDEX_FILE

    def bl(ticks):  # tiny Broadlink packet
        return base64.b64encode(bytes([0x26, 0, len(ticks), 0, *ticks])).decode()

    smartir_file = {
        "manufacturer": "Electra",
        "supportedModels": ["RC-3"],
        "commandsEncoding": "Base64",
        "supportedController": "Broadlink",
        "minTemperature": 16,
        "maxTemperature": 30,
        "precision": 1,
        "operationModes": ["cool"],
        "fanModes": ["auto"],
        "commands": {"off": bl([10, 20, 30]), "cool": {"auto": {str(t): bl([t, 5, t]) for t in range(16, 31)}}},
    }
    # The test config dir persists between runs: start without a cached copy.
    Path(hass.config.path("rss_ir_codes", "smartir", "climate", "1946.json")).unlink(missing_ok=True)
    sha = (await hass.async_add_executor_job(_read_json, _INDEX_FILE))["sha"]
    url = f"https://raw.githubusercontent.com/smartHomeHub/SmartIR/{sha}/codes/climate/1946.json"
    aioclient_mock.get(url, text=json.dumps(smartir_file))

    entry = await _add(hass, "ac", "מזגן סלון", None, "Electra", "smartir:1946")
    assert aioclient_mock.call_count == 1
    assert Path(hass.config.path("rss_ir_codes", "smartir", "climate", "1946.json")).is_file()

    entity_id = er.async_get(hass).async_get_entity_id("climate", DOMAIN, f"{entry.entry_id}_climate")
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": entity_id, "temperature": 25, "hvac_mode": "cool"}, blocking=True
    )
    assert ir_calls[-1] == C.decode_broadlink(bl([25, 5, 25]))

    # Reload uses the cached file - no second download.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1


async def test_bridge_offline_gives_clear_error(hass: HomeAssistant, ir_calls) -> None:
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    entry = await _add(hass, "ac", "מזגן", None, "Tadiran", LOCAL_1344)
    hass.services.async_remove("esphome", BRIDGE)
    entity_id = er.async_get(hass).async_get_entity_id("climate", DOMAIN, f"{entry.entry_id}_climate")
    with pytest.raises(HomeAssistantError, match="not found"):
        await hass.services.async_call("climate", "turn_on", {"entity_id": entity_id}, blocking=True)
