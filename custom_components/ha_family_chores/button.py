"""Send approval now, Pay now, Reset today."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from homeassistant.exceptions import HomeAssistantError

from .entity import ChoresEntity, child_device, settings_device
from .manager import ChoresManager


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    add([ChoreButton(m, "send_approval_now", "Send approval now", "mdi:send-check", None),
         ChoreButton(m, "pay_now", "Pay now", "mdi:cash-fast", None),
         ChoreButton(m, "reset_today", "Reset today", "mdi:restore", EntityCategory.CONFIG)],
        config_subentry_id=m.settings_sub_id)
    for slug, child in m.children.items():
        add([TransferButton(m, slug)], config_subentry_id=child.subentry_id)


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


class TransferButton(ChoresEntity, ButtonEntity):
    """Moves Transfer amount tokens from the Token bank into the $ bank."""

    _attr_icon = "mdi:bank-transfer-in"

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, "button", f"{m.ids(child)}_transfer_to_bank", f"{child}_transfer_to_bank", "Transfer to bank",
                         child_device(m, child))
        self.child = child

    async def async_press(self) -> None:
        try:
            self.m.transfer_now(self.child, "Transfer to bank button")
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
