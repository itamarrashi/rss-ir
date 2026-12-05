"""IR code decoding and lookup (pure Python, no Home Assistant imports).

Code files use the SmartIR JSON format (https://github.com/smartHomeHub/SmartIR):
  climate:      commands[mode][fan][swing?][temp] -> code,  commands["off"] -> code
  media_player: commands["on" | "off" | "volumeUp" | ... ] -> code, commands["sources"][name] -> code

Supported encodings (all converted to an ESPHome raw timing list [mark, -space, ...]):
  Raw     (ESPHome controller): list of ints, or a JSON string of such a list
  Base64  (Broadlink controller): Broadlink IR packet
  Pronto  : "0000 FREQ N1 N2 ..." learned Pronto hex
  NEC     : "32CD02" hex as printed in device manuals (customer code + data), see decode_nec
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any

# One Broadlink tick = 2^-15 s. Calibrated on 214 NEC codes in the SmartIR library:
# median header = 295 ticks -> 9003 µs (NEC nominal 9000). The often quoted 32.84 µs
# would stretch every code by 7.6%.
BROADLINK_TICK_US = 1_000_000 / 32768
# Pronto carrier unit: one carrier period = FREQ * 0.241246 µs.
PRONTO_UNIT_US = 0.241246

# Raw files made for these controllers use their own (non-timing) formats.
UNSUPPORTED_RAW_CONTROLLERS = {"xiaomi", "lookin"}


class UnsupportedCode(ValueError):
    """The code (or the whole file) can't be converted to raw timings."""


# ---------------------------------------------------------------------------
# Decoders
# ---------------------------------------------------------------------------
def decode_broadlink(b64: str) -> list[int]:
    """Broadlink base64 IR packet -> signed microsecond timings."""
    try:
        data = base64.b64decode(b64)
    except (binascii.Error, ValueError) as err:
        raise UnsupportedCode(f"invalid base64: {err}") from err
    if len(data) < 4 or data[0] != 0x26:
        # 0x26 = IR; 0xB2/0xD7 are RF packets, which an IR LED can't send.
        raise UnsupportedCode("not a Broadlink IR packet")
    repeat = data[1]
    length = data[2] | (data[3] << 8)
    payload = data[4 : 4 + length]

    durations: list[int] = []
    i = 0
    while i < len(payload):
        value = payload[i]
        i += 1
        if value == 0:  # long pulse: next two bytes, big-endian
            if i + 2 > len(payload):
                break
            value = (payload[i] << 8) | payload[i + 1]
            i += 2
        durations.append(round(value * BROADLINK_TICK_US))

    while durations and durations[-1] == 0:
        durations.pop()
    if not durations:
        raise UnsupportedCode("empty Broadlink packet")

    frame = [d if n % 2 == 0 else -d for n, d in enumerate(durations)]
    out = list(frame)
    for _ in range(repeat):
        if out[-1] > 0:  # make sure frames are separated by a gap
            out.append(-20000)
        out.extend(frame)
    return out


def decode_pronto(code: str) -> list[int]:
    """Raw Pronto hex ("0000 ...") -> signed microsecond timings."""
    try:
        words = [int(w, 16) for w in code.split()]
    except ValueError as err:
        raise UnsupportedCode(f"invalid pronto: {err}") from err
    if len(words) < 6 or words[0] != 0:
        raise UnsupportedCode("only raw (0000) pronto codes are supported")
    unit = words[1] * PRONTO_UNIT_US
    seq_len = 2 * (words[2] + words[3])
    seq = words[4 : 4 + seq_len]
    if not seq:
        raise UnsupportedCode("empty pronto sequence")
    return [round(v * unit) * (1 if n % 2 == 0 else -1) for n, v in enumerate(seq)]


def decode_raw(code: Any) -> list[int]:
    """ESPHome raw timings: a list, or a JSON string of a list."""
    if isinstance(code, str):
        try:
            code = json.loads(code)
        except ValueError as err:
            raise UnsupportedCode("raw code is not a JSON list") from err
    if not isinstance(code, list) or not code or not all(isinstance(v, (int, float)) for v in code):
        raise UnsupportedCode("raw code must be a non-empty list of numbers")
    return [int(v) for v in code]


NEC_HEADER = (9000, -4500)
NEC_BIT_MARK, NEC_ZERO_SPACE, NEC_ONE_SPACE = 560, -560, -1690


def decode_nec(code: Any) -> list[int]:
    """NEC code as printed in projector/TV manuals -> signed microsecond timings.

    "32CD02"   = customer code 32 CD + data 02 (4th byte = inverted data, added here)
    "32CD02FD" = all four bytes
    Spaces/dashes are ignored, so "32 CD 02" works too.
    """
    if not isinstance(code, str):
        raise UnsupportedCode("NEC code must be a hex string such as '32CD02'")
    text = code.replace(" ", "").replace("-", "").upper()
    try:
        raw = bytes.fromhex(text)
    except ValueError as err:
        raise UnsupportedCode(f"invalid NEC hex '{code}'") from err
    if len(raw) == 3:
        raw += bytes([raw[2] ^ 0xFF])
    if len(raw) != 4:
        raise UnsupportedCode(f"NEC code needs 3 or 4 bytes, got '{code}'")

    frame: list[int] = list(NEC_HEADER)
    for byte in raw:
        for bit in range(8):  # NEC sends each byte LSB first
            frame += [NEC_BIT_MARK, NEC_ONE_SPACE if byte >> bit & 1 else NEC_ZERO_SPACE]
    frame.append(NEC_BIT_MARK)
    return frame


def expand_sequence(code: Any) -> list[Any]:
    """A command may be a sequence of presses: ["32CD2E", "32CD2E"] (list of strings).

    Raw codes are lists of numbers, so they stay a single press.
    """
    if isinstance(code, list) and code and all(isinstance(c, str) for c in code):
        return list(code)
    return [code]


def file_supported(data: dict) -> bool:
    encoding = str(data.get("commandsEncoding", "")).lower()
    controller = str(data.get("supportedController", "")).lower()
    if encoding == "raw":
        return controller not in UNSUPPORTED_RAW_CONTROLLERS
    return encoding in ("base64", "pronto", "nec")


def decode_command(code: Any, data: dict) -> list[int]:
    """Decode one command of a code file according to the file's encoding."""
    if not file_supported(data):
        raise UnsupportedCode(
            f"encoding {data.get('commandsEncoding')}/{data.get('supportedController')} is not supported"
        )
    encoding = str(data.get("commandsEncoding", "")).lower()
    if encoding == "base64":
        return decode_broadlink(code)
    if encoding == "pronto":
        return decode_pronto(code)
    if encoding == "nec":
        return decode_nec(code)
    return decode_raw(code)


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------
def format_temperature(temp: float) -> str:
    """Same key format SmartIR uses: 24 -> "24", 24.5 -> "24.5"."""
    return f"{float(temp):g}"


def _is_code(node: Any) -> bool:
    return isinstance(node, (list, str))


def find_climate_command(
    data: dict, mode: str, fan: str | None, swing: str | None, temp: float
) -> Any:
    """Return the (undecoded) code for a climate state.

    Walks commands[mode][fan][swing][temp], tolerating files that skip a level
    (e.g. fan_only without temperatures) and temperatures that aren't listed
    (nearest one is used).
    """
    commands = data.get("commands", {})
    node = commands.get(mode)
    if node is None:
        raise KeyError(f"mode '{mode}' not in code file")

    levels: list[str | None] = []
    if data.get("fanModes"):
        levels.append(fan)
    if data.get("swingModes"):
        levels.append(swing)

    for key in levels:
        if _is_code(node):
            return node
        if key is not None and key in node:
            node = node[key]
        elif node and not _looks_like_temperatures(node):
            # Level exists but our value isn't in it: take the first entry.
            node = next(iter(node.values()))

    if _is_code(node):
        return node
    tkey = format_temperature(temp)
    if tkey in node:
        node = node[tkey]
    else:
        temps = {float(k): k for k in node if _is_number(k)}
        if not temps:
            raise KeyError(f"no temperature level for mode '{mode}'")
        nearest = min(temps, key=lambda t: abs(t - float(temp)))
        node = node[temps[nearest]]
    if not _is_code(node):
        raise KeyError(f"unexpected structure under mode '{mode}'")
    return node


def _is_number(text: str) -> bool:
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def _looks_like_temperatures(node: dict) -> bool:
    return bool(node) and all(_is_number(k) for k in node)


# Media player commands that become dedicated media_player features.
MEDIA_KEYS = ("on", "off", "volumeUp", "volumeDown", "mute", "previousChannel", "nextChannel")


def flat_commands(data: dict) -> dict[str, Any]:
    """All single commands of a (media) code file: {name: code}, sources as 'source:<name>'."""
    out: dict[str, Any] = {}
    for key, value in data.get("commands", {}).items():
        if _is_code(value):
            out[key] = value
        elif key == "sources" and isinstance(value, dict):
            for src, code in value.items():
                if _is_code(code):
                    out[f"source:{src}"] = code
    return out
