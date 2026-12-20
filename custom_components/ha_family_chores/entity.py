"""Shared entity bits: devices, IDs and updates."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME, PREFIX, VERSION
from .manager import ChoresManager


def settings_device(m: ChoresManager) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, f"{m.entry.entry_id}_settings")}, name=NAME,
                      manufacturer="HA Family Chores", model="Settings", sw_version=VERSION,
                      entry_type=DeviceEntryType.SERVICE)


def general_device(m: ChoresManager) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, f"{m.entry.entry_id}_general")}, name="General Chores",
                      manufacturer="HA Family Chores", model="General chores", sw_version=VERSION,
                      entry_type=DeviceEntryType.SERVICE)


def kid_chores_device(m: ChoresManager) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, f"{m.entry.entry_id}_kid_chores")}, name="Kid Chores",
                      manufacturer="HA Family Chores", model="Kid chores", sw_version=VERSION,
                      entry_type=DeviceEntryType.SERVICE)


def child_device(m: ChoresManager, child: str) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, f"{m.entry.entry_id}_child_{child}")},
                      name=m.children[child].name, manufacturer="HA Family Chores", model="Child",
                      sw_version=VERSION, entry_type=DeviceEntryType.SERVICE)


def child_chores_device(m: ChoresManager, child: str) -> DeviceInfo:
    """The child's chore checklist: chore switches, chore tokens, extra tokens, tokens today."""
    return DeviceInfo(identifiers={(DOMAIN, f"{m.entry.entry_id}_child_{child}_chores")},
                      name=f"{m.children[child].name} Chores", manufacturer="HA Family Chores", model="Child chores",
                      sw_version=VERSION, entry_type=DeviceEntryType.SERVICE,
                      via_device=(DOMAIN, f"{m.entry.entry_id}_child_{child}"))


class ChoresEntity(Entity):
    """Every entity reads from the manager and refreshes when it changes."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, m: ChoresManager, platform: str, object_id: str, key: str, name: str | None,
                 device: DeviceInfo) -> None:
        self.m = m
        self.entity_id = f"{platform}.{PREFIX}_{object_id}"
        self._attr_unique_id = f"{m.entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = device

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self.m.signal, self.async_write_ha_state))


def expected_unique_ids(m: ChoresManager) -> set[str]:
    """Every unique ID the current subentries should have (used to clean up leftovers)."""
    e = m.entry.entry_id
    ids = {f"{e}_{k}" for k in (
        "approval_time", "payout_time", "require_approval", "only_notify_when_needed", "reminder",
        "reminder_minutes", "auto_payout", "approved_today", "status", "last_payout",
        "send_approval_now", "pay_now", "reset_today")}
    if m.general_sub_id:
        ids.add(f"{e}_general_points")
    if m.kid_sub_id:
        ids.add(f"{e}_kid_chores")
    for g in m.general:
        ids |= {f"{e}_g:{g}_switch", f"{e}_g:{g}_weight"}
    for c in m.children:
        ids |= {f"{e}_{c}_{k}" for k in ("rate", "bank", "tokens", "extra", "points", "earnings", "total",
                                         "token_bank_value", "transfer_amount", "transfer_to_bank",
                                         "transfer_in", "transfer_preview")}
    for chore in m.kid_chores.values():
        for c in chore.kids:
            ids |= {f"{e}_k:{chore.slug}:{c}_switch", f"{e}_k:{chore.slug}:{c}_weight"}
    return ids


def expected_devices(m: ChoresManager) -> set[str]:
    e = m.entry.entry_id
    return ({f"{e}_settings", f"{e}_general", f"{e}_kid_chores"} | {f"{e}_child_{c}" for c in m.children}
            | {f"{e}_child_{c}_chores" for c in m.children})


def renamed_entity_ids(m: ChoresManager) -> dict[str, str]:
    """unique ID → the entity ID it should now have (0.1.2 points → tokens, 0.1.4 chore tokens → weight)."""
    e = m.entry.entry_id
    ids = {f"{e}_general_points": "sensor.family_chores_general_tokens_today"}
    for g in m.general:
        ids[f"{e}_g:{g}_weight"] = f"number.{PREFIX}_general_{g}_weight"
    for c in m.children:
        i = m.ids(c)
        ids[f"{e}_{c}_tokens"] = f"number.{PREFIX}_{i}_token_bank"
        ids[f"{e}_{c}_extra"] = f"number.{PREFIX}_{i}_extra_tokens"
        ids[f"{e}_{c}_points"] = f"sensor.{PREFIX}_{i}_tokens_today"
    for chore in m.kid_chores.values():
        for c in chore.kids:
            ids[f"{e}_k:{chore.slug}:{c}_weight"] = f"number.{PREFIX}_{m.ids(c)}_{chore.slug}_weight"
    return ids
