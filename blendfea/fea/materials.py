"""Material catalog: the server's GET /api/materials, with offline fallbacks (bpy-free).

The FEniCSx server is the only place materials are defined. The list shown in Blender
comes from, in order:

1. the server, once connected (`set_from_server`)
2. the last list fetched from any server, cached in the extension's user folder
3. `materials.json` next to this file, a snapshot that `scripts/build.py --fxclient`
   writes from the server repo's `server/fxserver/materials.py`

Blender stores a dropdown choice as the item's number, so every name keeps a fixed
number: the eleven presets of the old fixed list keep their old position (0-10, so old
.blend files open with the same material) and any other name gets a number from a hash
of the name. Adding, removing or reordering presets on the server never changes what a
saved file means.
"""

from __future__ import annotations

import json
import os
import zlib

SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "materials.json")

# The fixed list before the server provided it; position = number stored in .blend files.
LEGACY = ("PLA", "PLA+", "PETG", "ABS", "ASA", "PA12-CF", "Resin-Standard",
          "Al-6061-T6", "Steel-S235", "Steel-S355", "SS-304")

_state: dict = {"server": None, "cache": None, "snapshot": None, "cache_path": None}
_items: list = []      # Blender needs a live reference to the strings of dynamic enum items


def number(name: str) -> int:
    """Stable dropdown number for a preset name (fits Blender's signed 32-bit enum value)."""
    if name in LEGACY:
        return LEGACY.index(name)
    return 1000 + zlib.crc32(name.encode()) % 2_000_000_000


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def set_cache_path(path: str | None):
    """Where the last server list is kept (the extension's user folder)."""
    _state["cache_path"] = path
    _state["cache"] = _read(path) if path else None


def set_from_server(mats: dict):
    """Called after a successful GET /api/materials."""
    if not isinstance(mats, dict) or not mats:
        return
    _state["server"] = mats
    path = _state["cache_path"]
    if path:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(mats, fh, indent=1)
            os.replace(tmp, path)
            _state["cache"] = mats
        except OSError:
            pass


def reset():
    """Forget the server list (tests, or a different server URL)."""
    _state["server"] = None


def catalog() -> dict:
    """name -> properties, best source first (server, last cache, bundled snapshot)."""
    if _state["server"]:
        return _state["server"]
    if _state["cache"]:
        return _state["cache"]
    if _state["snapshot"] is None:
        _state["snapshot"] = _read(SNAPSHOT) or {}
    return _state["snapshot"]


def source() -> str:
    return "server" if _state["server"] else ("cache" if _state["cache"] else "snapshot")


def get(name: str) -> dict | None:
    return catalog().get(name)


def analysis_for(name: str) -> str:
    """The analysis a preset needs: the server says so with `analysis` (older servers:
    elastomers have criterion 'strain')."""
    m = get(name) or {}
    if "analysis" in m:
        return m["analysis"]
    return "hyperelastic" if m.get("criterion") == "strain" else "static"


def is_hyper(name: str) -> bool:
    return analysis_for(name) == "hyperelastic"


def is_fdm(name: str) -> bool:
    return (get(name) or {}).get("criterion") == "fdm"


def missing(name: str) -> bool:
    """True when connected and the server has no preset of this name."""
    return bool(_state["server"]) and name not in _state["server"]


def enum_items(current: str | None = None) -> list:
    """EnumProperty items (identifier, label, description, number). The current choice
    stays in the list, marked, even when the server doesn't offer it."""
    cat = catalog()
    out = [(n, m.get("label") or n, m.get("description", ""), number(n)) for n, m in cat.items()]
    if current and current not in cat:
        out.append((current, f"{current} (not on this server)",
                    "This preset isn't in the server's material list", number(current)))
    _items[:] = out or [("PLA", "PLA", "", 0)]
    return _items
