"""Build smartir_index.json for the rss_ir Home Assistant integration.

The integration ships only this small index (id, manufacturer, models). When a
user picks a model in the UI, Home Assistant downloads that single code file
from the SmartIR repo at the pinned commit and caches it under
/config/rss_ir_codes/.

Usage:
    python tools/build_smartir_index.py <extracted SmartIR repo dir> <commit sha>

Only files whose every command decodes to valid raw timings are listed, so a
model offered in the UI can always be sent.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "home_assistant" / "custom_components" / "rss_ir"
sys.path.insert(0, str(INTEGRATION))

import codes as C  # noqa: E402

TYPES = ("climate", "media_player")


def _all_codes(node):
    if isinstance(node, (list, str)):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _all_codes(value)


def main() -> int:
    repo = Path(sys.argv[1])
    sha = sys.argv[2]
    index: dict = {"source": "https://github.com/smartHomeHub/SmartIR", "license": "MIT", "sha": sha}
    for dev_type in TYPES:
        entries, skipped = [], 0
        for path in sorted((repo / "codes" / dev_type).glob("*.json"), key=lambda p: int(p.stem)):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not C.file_supported(data):
                    raise C.UnsupportedCode("encoding")
                count = 0
                for code in _all_codes(data.get("commands", {})):
                    raw = C.decode_command(code, data)
                    if any((v > 0) != (n % 2 == 0) for n, v in enumerate(raw)):
                        raise C.UnsupportedCode("timings don't alternate")
                    count += 1
                if not count:
                    raise C.UnsupportedCode("no commands")
            except (ValueError, KeyError, TypeError):
                skipped += 1
                continue
            models = [str(m) for m in data.get("supportedModels", []) if str(m).strip()]
            entries.append(
                {
                    "id": path.stem,
                    "manufacturer": str(data.get("manufacturer", "Unknown")).strip() or "Unknown",
                    "models": models or ["Unknown"],
                }
            )
        index[dev_type] = entries
        print(f"{dev_type}: {len(entries)} usable, {skipped} skipped")

    out = INTEGRATION / "smartir_index.json"
    out.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
