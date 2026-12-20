"""Weights, rates, banks, tokens, extra points and the reminder minutes."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SET_REMINDER_MINUTES
from .entity import ChoresEntity, child_device, general_device, settings_device
from .manager import ChoresManager, gkey, kkey


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    add([ReminderMinutes(m)])
    for g in m.general.values():
        add([Weight(m, gkey(g.slug), f"general_{g.slug}_tokens", f"{g.name} tokens", general_device(m))],
            config_subentry_id=g.subentry_id)
    for slug, child in m.children.items():
        add([Rate(m, slug), Bank(m, slug), TokenBank(m, slug), Extra(m, slug), TransferAmount(m, slug)],
            config_subentry_id=child.subentry_id)
    for c, child in m.children.items():
        add([Weight(m, kkey(chore.slug, c), f"{c}_{chore.slug}_tokens", f"{chore.name} tokens", child_device(m, c))
             for chore in m.kid_chores_for(c)], config_subentry_id=child.subentry_id)


class Weight(ChoresEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:star-circle-outline"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = "tokens"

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

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, "number", f"{child}_{self.kind}", f"{child}_{self.kind}", self.label,
                         child_device(m, child))
        self.child = child


class Rate(_ChildNumber):
    kind, label = "rate", "$ per token"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:cash-multiple"
    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 0.01
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = "$"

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
    _attr_native_unit_of_measurement = "$"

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
    _attr_native_unit_of_measurement = "tokens"

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, child)
        self.entity_id = f"number.family_chores_{child}_token_bank"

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
    _attr_icon = "mdi:star-plus"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = "tokens"

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, child)
        self.entity_id = f"number.family_chores_{child}_extra_tokens"

    @property
    def native_value(self) -> float:
        return self.m.extra(self.child)

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_extra(self.child, value)


class TransferAmount(_ChildNumber):
    kind, label = "transfer_amount", "Transfer amount"
    _attr_icon = "mdi:swap-horizontal"
    _attr_native_min_value = 0
    _attr_native_max_value = 1000000
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = "tokens"

    @property
    def native_value(self) -> float:
        return self.m.transfer_amount(self.child)

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_transfer_amount(self.child, value)


class ReminderMinutes(ChoresEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:timer-sand"
    _attr_native_min_value = 5
    _attr_native_max_value = 120
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = "min"

    def __init__(self, m: ChoresManager) -> None:
        super().__init__(m, "number", "reminder_minutes", "reminder_minutes", "Reminder minutes before payout",
                         settings_device(m))

    @property
    def native_value(self) -> float:
        return float(self.m.setting(SET_REMINDER_MINUTES))

    async def async_set_native_value(self, value: float) -> None:
        self.m.set_setting(SET_REMINDER_MINUTES, int(value))
