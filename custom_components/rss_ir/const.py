"""Constants for RSS IR."""

DOMAIN = "rss_ir"

# Config entry keys
CONF_BRIDGE = "bridge"  # ESPHome action name, e.g. "rss_smart_remote_ab734c_send_raw_ir_command"
CONF_KIND = "kind"  # ac | tv | projector | amplifier | media_other
CONF_BRAND = "brand"
CONF_CODE = "code"  # "smartir:1344" | "local:climate/rss_1344_esphome"
CONF_AREA = "area_id"
CONF_TEMP_SENSOR = "temperature_sensor"
CONF_HUMIDITY_SENSOR = "humidity_sensor"

BRIDGE_SUFFIX = "_send_raw_ir_command"
ESPHOME_DOMAIN = "esphome"

TYPE_CLIMATE = "climate"
TYPE_MEDIA = "media_player"

KIND_AC = "ac"
KINDS = ["ac", "tv", "projector", "amplifier", "media_other"]
KIND_TO_TYPE = {
    "ac": TYPE_CLIMATE,
    "tv": TYPE_MEDIA,
    "projector": TYPE_MEDIA,
    "amplifier": TYPE_MEDIA,
    "media_other": TYPE_MEDIA,
}

SMARTIR_URL = "https://raw.githubusercontent.com/smartHomeHub/SmartIR/{sha}/codes/{type}/{id}.json"
CACHE_DIR = "rss_ir_codes"  # under /config

# Pause between two IR frames sent back-to-back (e.g. "on" then mode).
INTER_COMMAND_DELAY = 0.6
# Pause between presses of one multi-press command, e.g. projector "off" + confirm.
SEQUENCE_DELAY = 1.0
