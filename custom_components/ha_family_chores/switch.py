"""Chore checkboxes and settings switches."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SET_AUTO_PAYOUT, SET_ONLY_WHEN_NEEDED, SET_REMINDER, SET_REQUIRE_APPROVAL
from .entity import ChoresEntity, child_chores_device, general_device, settings_device
from .manager import ChoresManager, gkey, kkey


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    add([
        SettingSwitch(m, SET_REQUIRE_APPROVAL, "Require approval", "mdi:account-check", True),
        SettingSwitch(m, SET_ONLY_WHEN_NEEDED, "Only notify when needed", "mdi:bell-badge-outline", True),
        SettingSwitch(m, SET_REMINDER, "Reminder", "mdi:bell-ring-outline", True),
        SettingSwitch(m, SET_AUTO_PAYOUT, "Auto payout", "mdi:calendar-clock", False),
        ApprovedSwitch(m),
    ], config_subentry_id=m.settings_sub_id)
    for g in m.general.values():
        add([ChoreSwitch(m, gkey(g.slug), f"general_{g.slug}", g.name, g.icon, general_device(m))],
            config_subentry_id=g.subentry_id)
    for c, child in m.children.items():
        add([ChoreSwitch(m, kkey(chore.slug, c), f"{m.ids(c)}_{chore.slug}", chore.name, chore.icon,
                             child_chores_device(m, c))
             for chore in m.kid_chores_for(c)], config_subentry_id=child.subentry_id)


class ChoreSwitch(ChoresEntity, SwitchEntity):
    def __init__(self, m: ChoresManager, key: str, object_id: str, name: str, icon: str, device) -> None:
        super().__init__(m, "switch", object_id, f"{key}_switch", name, device)
        self.key = key
        self._attr_icon = icon

    @property
    def is_on(self) -> bool:
        return self.m.is_done(self.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"tokens": self.m.weight(self.key)}

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.m.set_done(self.key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.m.set_done(self.key, False)


class SettingSwitch(ChoresEntity, SwitchEntity):
    def __init__(self, m: ChoresManager, key: str, name: str, icon: str, config: bool) -> None:
        super().__init__(m, "switch", key, key, name, settings_device(m))
        self.key = key
        self._attr_icon = icon
        if config:
            self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        return bool(self.m.setting(self.key))

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.m.set_setting(self.key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.m.set_setting(self.key, False)


class ApprovedSwitch(ChoresEntity, SwitchEntity):
    _attr_icon = "mdi:check-decagram"

    def __init__(self, m: ChoresManager) -> None:
        super().__init__(m, "switch", "approved_today", "approved_today", "Approved today", settings_device(m))

    @property
    def is_on(self) -> bool:
        return self.m.approved

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"answered_by": self.m.day.get("answered_by")}

    async def _who(self) -> str:
        user_id = self._context.user_id if self._context else None
        if user_id:
            for st in self.hass.states.async_all("person"):
                if st.attributes.get("user_id") == user_id:
                    return st.name
        return "Dashboard"

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.m.set_approved(True, await self._who())

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.m.set_approved(False, await self._who())
