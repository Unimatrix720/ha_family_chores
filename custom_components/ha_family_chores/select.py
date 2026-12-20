"""Transfer in: Dollars or Tokens (what each child's Transfer amount is in)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ChoresEntity, child_device
from .manager import ChoresManager

OPTIONS = {"Dollars": "dollars", "Tokens": "tokens"}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    for slug, child in m.children.items():
        add([TransferIn(m, slug)], config_subentry_id=child.subentry_id)


class TransferIn(ChoresEntity, SelectEntity):
    _attr_icon = "mdi:swap-horizontal-circle-outline"
    _attr_options = list(OPTIONS)

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, "select", f"{m.ids(child)}_transfer_in", f"{child}_transfer_in", "Transfer in",
                         child_device(m, child))
        self.child = child

    @property
    def current_option(self) -> str:
        return "Dollars" if self.m.transfer_mode(self.child) == "dollars" else "Tokens"

    async def async_select_option(self, option: str) -> None:
        self.m.set_transfer_mode(self.child, OPTIONS[option])
