"""Points, earnings, totals, status and last payout."""

from __future__ import annotations

import datetime as dt
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import STATUSES
from .entity import (
    ChoresEntity,
    child_chores_device,
    child_device,
    general_device,
    kid_chores_device,
    settings_device,
)
from .manager import ChoresManager, gkey, kkey


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            add: AddConfigEntryEntitiesCallback) -> None:
    m: ChoresManager = entry.runtime_data
    add([Status(m), LastPayout(m)], config_subentry_id=m.settings_sub_id)
    if m.general_sub_id:
        add([GeneralTokens(m)], config_subentry_id=m.general_sub_id)
    if m.kid_sub_id:
        add([KidChoresSummary(m)], config_subentry_id=m.kid_sub_id)
    for slug, child in m.children.items():
        add([TokensToday(m, slug), Earnings(m, slug), TokenBankValue(m, slug), Total(m, slug), TransferPreview(m, slug)],
            config_subentry_id=child.subentry_id)


class GeneralTokens(ChoresEntity, SensorEntity):
    _attr_icon = "mdi:home-heart"
    _attr_native_unit_of_measurement = "tokens"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, m: ChoresManager) -> None:
        super().__init__(m, "sensor", "general_tokens_today", "general_points", "Tokens today", general_device(m))

    @property
    def native_value(self) -> float:
        return self.m.general_tokens()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"done": [g.name for g in self.m.general.values() if self.m.is_done(gkey(g.slug))]}


class KidChoresSummary(ChoresEntity, SensorEntity):
    """Read-only list of the kid chores and who has each (gives the Kid Chores device an entity)."""

    _attr_icon = "mdi:format-list-checks"
    _attr_native_unit_of_measurement = "chores"

    def __init__(self, m: ChoresManager) -> None:
        super().__init__(m, "sensor", "kid_chores", "kid_chores", "Kid chores", kid_chores_device(m))

    @property
    def native_value(self) -> int:
        return len(self.m.kid_chores)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {c.name: [self.m.children[k].name for k in c.kids] for c in self.m.kid_chores.values()}


class _ChildSensor(ChoresEntity, SensorEntity):
    kind = ""
    label = ""
    on_chores_device = False

    def __init__(self, m: ChoresManager, child: str) -> None:
        device = child_chores_device(m, child) if self.on_chores_device else child_device(m, child)
        super().__init__(m, "sensor", f"{m.ids(child)}_{self.kind}", f"{child}_{self.kind}", self.label, device)
        self.child = child


class TokensToday(_ChildSensor):
    kind, label = "points", "Tokens today"     # unique ID kept from 0.1.0
    on_chores_device = True
    _attr_icon = "mdi:star-circle"
    _attr_native_unit_of_measurement = "tokens"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, child)
        self.entity_id = f"sensor.family_chores_{m.ids(child)}_tokens_today"

    @property
    def native_value(self) -> float:
        return self.m.tokens_today(self.child)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        own = [c.name for c in self.m.kid_chores_for(self.child) if self.m.is_done(kkey(c.slug, self.child))]
        return {"chores_done": own, "general_tokens": self.m.general_tokens(), "extra_tokens": self.m.extra(self.child)}


class Earnings(_ChildSensor):
    kind, label = "earnings", "Earnings today"
    _attr_icon = "mdi:cash"
    _attr_native_unit_of_measurement = "$"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    def __init__(self, m: ChoresManager, child: str) -> None:
        super().__init__(m, child)
        self.entity_id = f"sensor.family_chores_{m.ids(child)}_earnings_today"

    @property
    def native_value(self) -> float:
        return self.m.earnings(self.child)


class TokenBankValue(_ChildSensor):
    kind, label = "token_bank_value", "Token bank value"
    _attr_icon = "mdi:cash-sync"
    _attr_native_unit_of_measurement = "$"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    @property
    def native_value(self) -> float:
        return self.m.token_bank_value(self.child)


class Total(_ChildSensor):
    kind, label = "total", "Total value"
    _attr_icon = "mdi:piggy-bank-outline"
    _attr_native_unit_of_measurement = "$"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2

    @property
    def native_value(self) -> float:
        return self.m.total_value(self.child)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"bank": self.m.bank(self.child), "token_bank_value": self.m.token_bank_value(self.child),
                "earnings_today": self.m.earnings(self.child)}


class TransferPreview(_ChildSensor):
    """The other side of Transfer to bank: tokens taken (dollars mode) or dollars added (tokens mode)."""

    kind, label = "transfer_preview", "Transfer preview"
    _attr_icon = "mdi:bank-transfer"

    @property
    def native_value(self) -> float | None:
        p = self.m.preview(self.child)
        return p["tokens"] if p["mode"] == "dollars" else p["dollars"]

    @property
    def native_unit_of_measurement(self) -> str:
        return "tokens" if self.m.transfer_mode(self.child) == "dollars" else "$"

    @property
    def suggested_display_precision(self) -> int:
        return 0 if self.m.transfer_mode(self.child) == "dollars" else 2

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.m.preview(self.child)


class Status(ChoresEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES
    _attr_translation_key = "status"
    _attr_icon = "mdi:clipboard-check-outline"

    def __init__(self, m: ChoresManager) -> None:
        super().__init__(m, "sensor", "status", "status", None, settings_device(m))
        del self._attr_name   # name comes from the translation

    @property
    def native_value(self) -> str:
        return self.m.status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.m.day
        return {"payout_for": d.get("for"), "answered_by": d.get("answered_by"),
                "request_sent": bool(d.get("sent")), "totals": self.m.totals_text()}


class LastPayout(ChoresEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:cash-check"

    def __init__(self, m: ChoresManager) -> None:
        super().__init__(m, "sensor", "last_payout", "last_payout", "Last payout", settings_device(m))

    @property
    def native_value(self) -> dt.datetime | None:
        lp = self.m.data.get("last_payout")
        return dt_util.parse_datetime(lp["time"]) if lp else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        lp = self.m.data.get("last_payout") or {}
        paid = {self.m.children[s].name if s in self.m.children else s: v for s, v in (lp.get("paid") or {}).items()}
        return {"result": lp.get("status"), "reason": lp.get("reason"), "approved_by": lp.get("by"),
                "paid": paid, "for": lp.get("for")}
