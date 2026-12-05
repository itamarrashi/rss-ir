"""UI setup: add an IR device to a room, pick its bridge and model; change them later."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er, selector
from homeassistant.util import slugify

from .const import (
    BRIDGE_SUFFIX,
    CONF_AREA,
    CONF_BRAND,
    CONF_BRIDGE,
    CONF_CODE,
    CONF_HUMIDITY_SENSOR,
    CONF_KIND,
    CONF_TEMP_SENSOR,
    DOMAIN,
    ESPHOME_DOMAIN,
    KIND_AC,
    KIND_TO_TYPE,
    KINDS,
    TYPE_CLIMATE,
)
from .library import CodeLoadError, async_get_catalog, async_load_code_file, brand_of, brands, models_for_brand


# --------------------------------------------------------------------------- helpers
def _bridges(hass: HomeAssistant) -> list[str]:
    """ESPHome actions that can send raw IR: one per bridge (room unit)."""
    services = hass.services.async_services().get(ESPHOME_DOMAIN, {})
    return sorted(name for name in services if name.endswith(BRIDGE_SUFFIX))


def _bridge_device(hass: HomeAssistant, bridge: str) -> dr.DeviceEntry | None:
    """The ESPHome device behind a bridge action (matched by node name)."""
    node = bridge.removesuffix(BRIDGE_SUFFIX)
    dev_reg = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(ESPHOME_DOMAIN):
        for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
            names = {
                slugify(device.name or ""),
                slugify(device.name_by_user or ""),
                slugify(str(entry.data.get("device_name", ""))),
            }
            if node in names:
                return device
    return None


def _bridge_sensor(hass: HomeAssistant, bridge: str, device_class: str) -> str | None:
    device = _bridge_device(hass, bridge)
    if device is None:
        return None
    for ent in er.async_entries_for_device(er.async_get(hass), device.id):
        if ent.domain == "sensor" and (ent.device_class or ent.original_device_class) == device_class:
            return ent.entity_id
    return None


def _select(options: list, translation_key: str | None = None, mode=selector.SelectSelectorMode.DROPDOWN):
    config = selector.SelectSelectorConfig(options=options, mode=mode)
    if translation_key:
        config["translation_key"] = translation_key
    return selector.SelectSelector(config)


class _IrFlowMixin:
    """Steps shared by the add-device flow and the 'Configure' (options) flow."""

    hass: HomeAssistant
    _data: dict[str, Any]

    def _schema_bridge(self, include_kind: bool) -> vol.Schema:
        fields: dict = {}
        if include_kind:
            fields[vol.Required(CONF_KIND, default=self._data.get(CONF_KIND, KIND_AC))] = _select(
                KINDS, translation_key="kind", mode=selector.SelectSelectorMode.LIST
            )
        fields[vol.Required(CONF_BRIDGE, default=self._data.get(CONF_BRIDGE, vol.UNDEFINED))] = _select(
            _bridges(self.hass)
        )
        return vol.Schema(fields)

    async def _schema_details(self, include_name: bool) -> vol.Schema:
        dev_type = KIND_TO_TYPE[self._data[CONF_KIND]]
        catalog = await async_get_catalog(self.hass, dev_type)
        area = self._data.get(CONF_AREA)
        if area is None and (bridge_dev := _bridge_device(self.hass, self._data[CONF_BRIDGE])):
            area = bridge_dev.area_id  # default room = the bridge's room
        brand = self._data.get(CONF_BRAND) or brand_of(catalog, self._data.get(CONF_CODE, ""))
        fields: dict = {}
        if include_name:
            fields[vol.Required(CONF_NAME, default=self._data.get(CONF_NAME, vol.UNDEFINED))] = (
                selector.TextSelector()
            )
        fields[vol.Optional(CONF_AREA, description={"suggested_value": area})] = selector.AreaSelector()
        fields[vol.Required(CONF_BRAND, default=brand or vol.UNDEFINED)] = _select(brands(catalog))
        return vol.Schema(fields)

    async def _schema_model(self) -> vol.Schema:
        dev_type = KIND_TO_TYPE[self._data[CONF_KIND]]
        catalog = await async_get_catalog(self.hass, dev_type)
        models = models_for_brand(catalog, self._data[CONF_BRAND])
        current = self._data.get(CONF_CODE)
        default = current if any(m["value"] == current for m in models) else models[0]["value"]
        fields: dict = {vol.Required(CONF_CODE, default=default): _select(models)}
        if dev_type == TYPE_CLIMATE:
            bridge = self._data[CONF_BRIDGE]
            temp = self._data.get(CONF_TEMP_SENSOR) or _bridge_sensor(self.hass, bridge, "temperature")
            hum = self._data.get(CONF_HUMIDITY_SENSOR) or _bridge_sensor(self.hass, bridge, "humidity")
            fields[vol.Optional(CONF_TEMP_SENSOR, description={"suggested_value": temp})] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            )
            fields[vol.Optional(CONF_HUMIDITY_SENSOR, description={"suggested_value": hum})] = (
                selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor", device_class="humidity"))
            )
        return vol.Schema(fields)

    async def _validate_code(self, ref: str) -> str | None:
        """Download/parse the chosen file now, so errors show in the form."""
        try:
            await async_load_code_file(self.hass, ref, KIND_TO_TYPE[self._data[CONF_KIND]])
        except CodeLoadError:
            return "code_load_failed"
        return None


# --------------------------------------------------------------------------- add device
class RssIrConfigFlow(_IrFlowMixin, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if not _bridges(self.hass):
            return self.async_abort(reason="no_bridges")
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_details()
        return self.async_show_form(step_id="user", data_schema=self._schema_bridge(include_kind=True))

    async def async_step_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_model()
        return self.async_show_form(step_id="details", data_schema=await self._schema_details(include_name=True))

    async def async_step_model(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data.update(user_input)
            if (error := await self._validate_code(user_input[CONF_CODE])) is None:
                title = self._data.pop(CONF_NAME)
                return self.async_create_entry(title=title, data=self._data)
            errors["base"] = error
        return self.async_show_form(step_id="model", data_schema=await self._schema_model(), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return RssIrOptionsFlow()


# --------------------------------------------------------------------------- change device
class RssIrOptionsFlow(_IrFlowMixin, OptionsFlow):
    """Change bridge, room or model of an existing IR device - no YAML, no flashing."""

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if not self._data:
            self._data = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_details()
        return self.async_show_form(step_id="init", data_schema=self._schema_bridge(include_kind=False))

    async def async_step_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if user_input[CONF_BRAND] != self._data.get(CONF_BRAND):
                self._data.pop(CONF_CODE, None)
            self._data.update(user_input)
            self._data[CONF_AREA] = user_input.get(CONF_AREA)  # cleared field = no room
            return await self.async_step_model()
        return self.async_show_form(step_id="details", data_schema=await self._schema_details(include_name=False))

    async def async_step_model(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data.update(user_input)
            for key in (CONF_TEMP_SENSOR, CONF_HUMIDITY_SENSOR):
                if key not in user_input:
                    self._data.pop(key, None)
            if (error := await self._validate_code(user_input[CONF_CODE])) is None:
                self._move_device_to_area()
                return self.async_create_entry(data=self._data)
            errors["base"] = error
        return self.async_show_form(step_id="model", data_schema=await self._schema_model(), errors=errors)

    def _move_device_to_area(self) -> None:
        dev_reg = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(dev_reg, self.config_entry.entry_id):
            if device.area_id != self._data.get(CONF_AREA):
                dev_reg.async_update_device(device.id, area_id=self._data.get(CONF_AREA))
