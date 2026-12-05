"""Code library: SmartIR index + on-demand download, bundled and user-local files."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import codes as C
from .const import CACHE_DIR, DOMAIN, SMARTIR_URL

_LOGGER = logging.getLogger(__name__)

_INTEGRATION_DIR = Path(__file__).parent
_BUNDLED_DIR = _INTEGRATION_DIR / "codes"
_INDEX_FILE = _INTEGRATION_DIR / "smartir_index.json"


class CodeLoadError(HomeAssistantError):
    """A code file could not be loaded."""


def _user_dir(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(CACHE_DIR))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _scan_local(dirs: list[Path], dev_type: str) -> list[dict]:
    """Code files a user (or this integration) placed on disk."""
    entries = []
    seen: set[str] = set()
    for base in dirs:  # earlier dirs win on equal file names
        folder = base / dev_type
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            if path.stem in seen:
                continue
            seen.add(path.stem)
            try:
                data = _read_json(path)
            except (OSError, ValueError) as err:
                _LOGGER.warning("Skipping unreadable code file %s: %s", path, err)
                continue
            if not isinstance(data, dict) or not C.file_supported(data):
                _LOGGER.warning("Skipping unsupported code file %s", path)
                continue
            entries.append(
                {
                    "ref": f"local:{dev_type}/{path.stem}",
                    "manufacturer": str(data.get("manufacturer", "Unknown")),
                    "models": [str(m) for m in data.get("supportedModels", [])] or [path.stem],
                    "local": True,
                }
            )
    return entries


async def async_get_catalog(hass: HomeAssistant, dev_type: str) -> list[dict]:
    """All selectable code files for a device type: local first, then SmartIR."""
    store = hass.data.setdefault(DOMAIN, {})
    if "index" not in store:
        store["index"] = await hass.async_add_executor_job(_read_json, _INDEX_FILE)
    index = store["index"]
    local = await hass.async_add_executor_job(
        _scan_local, [_user_dir(hass) / "local", _BUNDLED_DIR], dev_type
    )
    smartir = [
        {"ref": f"smartir:{e['id']}", "manufacturer": e["manufacturer"], "models": e["models"], "local": False}
        for e in index.get(dev_type, [])
    ]
    return local + smartir


def brands(catalog: list[dict]) -> list[str]:
    return sorted({e["manufacturer"] for e in catalog}, key=str.casefold)


def models_for_brand(catalog: list[dict], brand: str) -> list[dict]:
    """[{value: ref, label: ...}] for one manufacturer."""
    out = []
    for e in catalog:
        if e["manufacturer"] != brand:
            continue
        ref_id = e["ref"].split(":", 1)[1].split("/")[-1]
        tag = "local" if e["local"] else f"SmartIR {ref_id}"
        out.append({"value": e["ref"], "label": f"{', '.join(e['models'])}  ({tag})"})
    return out


def brand_of(catalog: list[dict], ref: str) -> str | None:
    return next((e["manufacturer"] for e in catalog if e["ref"] == ref), None)


async def async_load_code_file(hass: HomeAssistant, ref: str, dev_type: str) -> dict:
    """Load (download + cache on disk if needed) and validate one code file.

    Read from disk every time (files are small), so an edited local file takes
    effect on "Reload" of the device - no Home Assistant restart.
    """
    source, _, ident = ref.partition(":")
    if source == "local":
        sub_type, _, stem = ident.partition("/")
        # A user file with the same name overrides the bundled one.
        candidates = [_user_dir(hass) / "local" / sub_type / f"{stem}.json", _BUNDLED_DIR / sub_type / f"{stem}.json"]
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            raise CodeLoadError(f"Local code file '{ident}' not found")
        data = await hass.async_add_executor_job(_read_json, path)
    elif source == "smartir":
        data = await _async_smartir_file(hass, ident, dev_type)
    else:
        raise CodeLoadError(f"Unknown code reference '{ref}'")

    if not isinstance(data, dict) or "commands" not in data or not C.file_supported(data):
        raise CodeLoadError(f"Code file '{ref}' is not supported")
    return data


async def _async_smartir_file(hass: HomeAssistant, code_id: str, dev_type: str) -> dict:
    cache = _user_dir(hass) / "smartir" / dev_type / f"{code_id}.json"
    if await hass.async_add_executor_job(cache.is_file):
        return await hass.async_add_executor_job(_read_json, cache)

    store = hass.data.setdefault(DOMAIN, {})
    if "index" not in store:
        store["index"] = await hass.async_add_executor_job(_read_json, _INDEX_FILE)
    url = SMARTIR_URL.format(sha=store["index"]["sha"], type=dev_type, id=code_id)
    session = async_get_clientsession(hass)
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            text = await resp.text()
        data = json.loads(text)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise CodeLoadError(f"Download of SmartIR {dev_type}/{code_id} failed: {err}") from err

    def _write() -> None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(text, encoding="utf-8")

    await hass.async_add_executor_job(_write)
    _LOGGER.info("Downloaded SmartIR %s/%s to %s", dev_type, code_id, cache)
    return data
