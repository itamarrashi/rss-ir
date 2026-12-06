"""Decoder and lookup tests (no Home Assistant needed)."""

import base64

import pytest

from custom_components.rss_ir import codes as C


def _broadlink(ticks: list[int], repeat: int = 0) -> str:
    body = bytearray()
    for t in ticks:
        if t > 255:
            body += bytes([0, t >> 8, t & 0xFF])
        else:
            body.append(t)
    return base64.b64encode(bytes([0x26, repeat, len(body) & 0xFF, len(body) >> 8]) + body).decode()


def test_broadlink_nec_header_is_9000us():
    raw = C.decode_broadlink(_broadlink([295, 148, 18, 55]))
    assert raw[0] == pytest.approx(9000, abs=10)
    assert raw[1] == pytest.approx(-4500, abs=20)
    assert raw[0] > 0 > raw[1] and raw[2] > 0 > raw[3]


def test_broadlink_repeat_and_rf_rejected():
    raw = C.decode_broadlink(_broadlink([100, 50, 20], repeat=1))
    assert len(raw) == 3 + 1 + 3  # frame, gap, frame
    assert raw[3] < 0
    rf = base64.b64encode(bytes([0xB2, 0, 2, 0, 10, 10])).decode()
    with pytest.raises(C.UnsupportedCode):
        C.decode_broadlink(rf)


def test_pronto():
    # 38 kHz (0x006D), 2 burst pairs
    raw = C.decode_pronto("0000 006D 0002 0000 0156 00AB 0015 0040")
    assert raw[0] == pytest.approx(9000, rel=0.02) and raw[1] < 0


def test_raw_and_encoding_rules():
    assert C.decode_command("[100, -200, 300]", {"commandsEncoding": "Raw", "supportedController": "ESPHome"}) == [100, -200, 300]
    with pytest.raises(C.UnsupportedCode):
        C.decode_command("abc", {"commandsEncoding": "Raw", "supportedController": "Xiaomi"})


CLIMATE = {
    "commandsEncoding": "Raw",
    "fanModes": ["auto", "low"],
    "swingModes": ["static"],
    "commands": {
        "off": [1, -1, 1],
        "cool": {
            "auto": {"static": {"24": [24, -1, 24], "25": [25, -1, 25]}},
            "low": {"static": {"24": [124, -1, 124]}},
        },
        "fan_only": {"auto": {"static": [7, -7, 7]}},  # no temperature level
    },
}


def test_climate_lookup():
    assert C.find_climate_command(CLIMATE, "cool", "auto", "static", 24) == [24, -1, 24]
    assert C.find_climate_command(CLIMATE, "cool", "auto", "static", 25.4) == [25, -1, 25]  # nearest
    assert C.find_climate_command(CLIMATE, "cool", "turbo", "static", 24) == [24, -1, 24]  # unknown fan
    assert C.find_climate_command(CLIMATE, "fan_only", "auto", "static", 24) == [7, -7, 7]
    with pytest.raises(KeyError):
        C.find_climate_command(CLIMATE, "heat", "auto", "static", 24)


# Captured from a real Optoma HD141X remote ("power on"), community.home-assistant.io/t/394268
HD141X_POWER_ON = [8960, -4459, 566, -547, 565, -1658, 566, -547, 565, -548, 564, -1658, 566, -1658, 565, -548, 565, -570, 542, -1658, 565, -571, 542, -1658, 565, -1659, 565, -571, 541, -571, 541, -1659, 565, -1659, 565, -571, 541, -1659, 565, -571, 541, -571, 541, -571, 541, -571, 541, -571, 541, -571, 541, -1683, 541, -571, 541, -1683, 541, -1682, 542, -1682, 541, -1683, 541, -1683, 541, -1683, 541]
HD141X_POWER_OFF = [8937, -4485, 564, -549, 564, -1660, 562, -550, 563, -550, 562, -1661, 538, -1686, 562, -572, 540, -572, 541, -1683, 540, -572, 540, -1684, 541, -1683, 539, -573, 516, -596, 516, -1708, 540, -1684, 540, -572, 540, -1683, 540, -1684, 540, -1685, 539, -573, 539, -1685, 539, -572, 516, -596, 540, -1684, 540, -572, 540, -572, 540, -573, 539, -1685, 539, -573, 539, -1685, 540, -1683, 540]


@pytest.mark.parametrize("code, captured", [("32CD02", HD141X_POWER_ON), ("32 CD 2E", HD141X_POWER_OFF)])
def test_nec_matches_real_remote(code, captured):
    ours = C.decode_command(code, {"commandsEncoding": "NEC"})
    assert len(ours) == len(captured)
    for a, b in zip(ours, captured):
        assert (a > 0) == (b > 0)
        assert a == pytest.approx(b, rel=0.12)  # same bits, normal timing tolerance


def test_nec_formats():
    assert C.decode_nec("32CD02FD") == C.decode_nec("32CD02") == C.decode_nec("32-cd-02")
    for bad in ("32CD", "32CD02FD00", "ZZCD02", 123):
        with pytest.raises(C.UnsupportedCode):
            C.decode_nec(bad)


def test_every_bundled_code_file_decodes():
    """Each command of each bundled file must turn into valid timings."""
    import json
    from pathlib import Path

    root = Path(C.__file__).parent / "codes"
    files = sorted(root.rglob("*.json"))
    assert any(f.stem == "onkyo_tx_sr607" for f in files)
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert C.file_supported(data), path.name
        if path.parent.name != "media_player":
            continue
        for name, code in C.flat_commands(data).items():
            for press in C.expand_sequence(code):
                raw = C.decode_command(press, data)
                assert raw[0] > 0 and all((v > 0) == (n % 2 == 0) for n, v in enumerate(raw)), (path.name, name)


def test_onkyo_matches_irdb():
    # IRDB Onkyo/Receiver: POWER = NEC1 210,109,4 ; DVD = NEC1 210,108,140
    assert C.decode_nec("D26D04") == C.decode_nec(f"{210:02X}{109:02X}{4:02X}")
    assert C.decode_nec("D26C8C") == C.decode_nec(f"{210:02X}{108:02X}{140:02X}")


def test_sequence():
    assert C.expand_sequence(["32CD2E", "32CD2E"]) == ["32CD2E", "32CD2E"]
    assert C.expand_sequence([100, -200, 300]) == [[100, -200, 300]]
    assert C.expand_sequence("32CD02") == ["32CD02"]


def test_flat_commands():
    data = {"commands": {"on": [1], "off": [2], "sources": {"HDMI 1": [3]}, "nested": {"x": [4]}}}
    assert C.flat_commands(data) == {"on": [1], "off": [2], "source:HDMI 1": [3]}
