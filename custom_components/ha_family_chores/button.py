"""Send approval now, Pay now, Reset today."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ChoresEntity, settings_device
from .manager import ChoresManager


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    add([ChoreButton(m, "send_approval_now", "Send approval now", "mdi:send-check", None),
         ChoreButton(m, "pay_now", "Pay now", "mdi:cash-fast", None),
         ChoreButton(m, "reset_today", "Reset today", "mdi:restore", EntityCategory.CONFIG)])


class ChoreButton(ChoresEntity, ButtonEntity):
    def __init__(self, m: ChoresManager, key: str, name: str, icon: str, category) -> None:
        super().__init__(m, "button", key, key, name, settings_device(m))
        self.key = key
        self._attr_icon = icon
        self._attr_entity_category = category

    async def async_press(self) -> None:
        if self.key == "send_approval_now":
            await self.m.async_send_approval()
        elif self.key == "pay_now":
            await self.m.async_payout(manual=True)
        else:
            await self.m.async_reset_today()
