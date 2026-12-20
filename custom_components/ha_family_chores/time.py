"""Approval and payout times."""

from __future__ import annotations

import datetime as dt

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SET_APPROVAL_TIME, SET_PAYOUT_TIME
from .entity import ChoresEntity, settings_device
from .manager import ChoresManager, parse_time


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    add([ChoreTime(m, SET_APPROVAL_TIME, "Approval time", "mdi:bell-clock"),
         ChoreTime(m, SET_PAYOUT_TIME, "Payout time", "mdi:cash-clock")], config_subentry_id=m.settings_sub_id)


class ChoreTime(ChoresEntity, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, m: ChoresManager, key: str, name: str, icon: str) -> None:
        super().__init__(m, "time", key, key, name, settings_device(m))
        self.key = key
        self._attr_icon = icon

    @property
    def native_value(self) -> dt.time:
        return parse_time(self.m.setting(self.key))

    async def async_set_value(self, value: dt.time) -> None:
        self.m.set_setting(self.key, value.strftime("%H:%M:%S"))
