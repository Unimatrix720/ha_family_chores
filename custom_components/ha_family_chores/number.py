"""Chore tokens, $ per token, banks, extra tokens, transfer amount and the reminder minutes.

No units on these: HA draws a box number's unit with no space ("8tokens"), and each name
already says what the number is. Sensors keep their units.
"""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SET_REMINDER_MINUTES
from .entity import ChoresEntity, child_chores_device, child_device, general_device, settings_device
from .manager import ChoresManager, gkey, kkey


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    add([ReminderMinutes(m)], config_subentry_id=m.settings_sub_id)
    for g in m.general.values():
        add([Weight(m, gkey(g.slug), f"general_{g.slug}_weight", f"{g.name} weight", general_device(m))],
            config_subentry_id=g.subentry_id)
    for slug, child in m.children.items():
        add([Rate(m, slug), Bank(m, slug), TokenBank(m, slug), Extra(m, slug), TransferAmount(m, slug)],
            config_subentry_id=child.subentry_id)
    for c, child in m.children.items():
        add([Weight(m, kkey(chore.slug, c), f"{m.ids(c)}_{chore.slug}_weight", f"{chore.name} weight",
                    child_chores_device(m, c))
             for chore in m.kid_chores_for(c)], config_subentry_id=child.subentry_id)


class Weight(ChoresEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:star-circle-outline"
    _attr_native_min_value = 0
    _attr_native_max_value = 1000
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, m: ChoresManager, key: str, object_id: str, name: str, device) -> None:
        super().__init__(m, "number", object_id, f"{key}_weight", name, device)
        self.key = key

    @property
    def native_value(self) -> float:
        return self.m.weight(self.key)

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_weight(self.key, value)


class _ChildNumber(ChoresEntity, NumberEntity):
    kind = ""
    label = ""
    on_chores_device = False

    def __init__(self, m: ChoresManager, child: str) -> None:
        device = child_chores_device(m, child) if self.on_chores_device else child_device(m, child)
        super().__init__(m, "number", f"{m.ids(child)}_{self.kind}", f"{child}_{self.kind}", self.label, device)
        self.child = child


class Rate(_ChildNumber):
    kind, label = "rate", "$ per token"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:cash-multiple"
    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 0.01
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.m.rate(self.child)

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_rate(self.child, value)


class Bank(_ChildNumber):
    kind, label = "bank", "Bank"
    _attr_icon = "mdi:piggy-bank"
    _attr_native_min_value = 0
    _attr_native_max_value = 100000
    _attr_native_step = 0.01
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.m.bank(self.child)

    async def async_set_native_value(self, value: float) -> None:
        try:
            self.m.adjust_bank(self.child, round(value - self.m.bank(self.child), 2), "Set on the dashboard")
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err


class TokenBank(_ChildNumber):
    kind, label = "tokens", "Token bank"     # unique ID kept from 0.1.0
    _attr_icon = "mdi:star-four-points"
    _attr_native_min_value = 0
    _attr_native_max_value = 1000000
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, child)
        self.entity_id = f"number.family_chores_{m.ids(child)}_token_bank"

    @property
    def native_value(self) -> float:
        return self.m.token_bank(self.child)

    async def async_set_native_value(self, value: float) -> None:
        try:
            self.m.adjust_tokens(self.child, value - self.m.token_bank(self.child), "Set on the dashboard")
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err


class Extra(_ChildNumber):
    kind, label = "extra", "Extra tokens"
    on_chores_device = True
    _attr_icon = "mdi:star-plus"
    _attr_native_min_value = 0
    _attr_native_max_value = 1000
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, child)
        self.entity_id = f"number.family_chores_{m.ids(child)}_extra_tokens"

    @property
    def native_value(self) -> float:
        return self.m.extra(self.child)

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_extra(self.child, value)


class TransferAmount(_ChildNumber):
    """In dollars or tokens, following the child's Transfer in dropdown."""

    kind, label = "transfer_amount", "Transfer amount"
    _attr_icon = "mdi:swap-horizontal"
    _attr_native_min_value = 0
    _attr_native_max_value = 1000000
    _attr_mode = NumberMode.BOX

    @property
    def native_step(self) -> float:
        return 0.01 if self.m.transfer_mode(self.child) == "dollars" else 1

    @property
    def native_value(self) -> float:
        return self.m.transfer_amount(self.child)

    @property
    def extra_state_attributes(self) -> dict:
        return {"transfer_in": self.m.transfer_mode(self.child)}

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_transfer_amount(self.child, value)


class ReminderMinutes(ChoresEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:timer-sand"
    _attr_native_min_value = 5
    _attr_native_max_value = 120
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, m: ChoresManager) -> None:
        super().__init__(m, "number", "reminder_minutes", "reminder_minutes", "Reminder minutes before payout",
                         settings_device(m))

    @property
    def native_value(self) -> float:
        return float(self.m.setting(SET_REMINDER_MINUTES))

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_setting(SET_REMINDER_MINUTES, int(value))
