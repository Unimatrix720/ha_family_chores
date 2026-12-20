"""Download diagnostics: settings, values, today and history."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    m = entry.runtime_data
    return {
        "options": {k: (len(v) if isinstance(v, list) else v) for k, v in entry.options.items()},
        "children": {s: c.name for s, c in m.children.items()},
        "general_chores": {s: c.name for s, c in m.general.items()},
        "kid_chores": {s: {"name": c.name, "kids": c.kids} for s, c in m.kid_chores.items()},
        "data": m.data,
    }
