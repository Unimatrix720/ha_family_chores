"""HA Family Chores — a kids' chore chart with approval and nightly payout."""

from __future__ import annotations

import datetime as dt
import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from awesomeversion import AwesomeVersion

from homeassistant.const import __version__ as HA_VERSION, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, MIN_HA_VERSION, OLD_AUTOMATION_IDS, OPT_APPROVERS, SET_REQUIRE_APPROVAL
from .entity import (
    child_chores_device,
    child_device,
    expected_devices,
    expected_unique_ids,
    renamed_entity_ids,
)
from .manager import ChoresManager
from .migrate import async_prepare_subentries

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BUTTON, Platform.NUMBER, Platform.SELECT, Platform.SENSOR, Platform.SWITCH, Platform.TIME]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ChoresConfigEntry = ConfigEntry[ChoresManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    _register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ChoresConfigEntry) -> bool:
    if AwesomeVersion(HA_VERSION) < AwesomeVersion(MIN_HA_VERSION):
        raise ConfigEntryError(f"HA Family Chores needs Home Assistant {MIN_HA_VERSION} or newer "
                               f"(this is {HA_VERSION}). Update Home Assistant, then restart.")
    async_prepare_subentries(hass, entry)
    m = ChoresManager(hass, entry)
    await m.async_load()
    _rename_entities(hass, m)
    entry.runtime_data = m
    _make_child_devices(hass, m)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _cleanup(hass, m)
    await m.async_start()
    entry.async_on_unload(m.async_stop)
    entry.async_on_unload(entry.add_update_listener(_reload))

    @callback
    def check_repairs(*_args) -> None:
        _repairs(hass, m)

    check_repairs()
    entry.async_on_unload(async_dispatcher_connect(hass, m.signal, check_repairs))
    entry.async_on_unload(async_track_time_interval(hass, check_repairs, dt.timedelta(minutes=30)))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ChoresConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_flush()
    return ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    for issue in ("old_automations", "time_order", "no_approvers"):
        ir.async_delete_issue(hass, DOMAIN, f"{issue}_{entry.entry_id}")


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _rename_entities(hass: HomeAssistant, m: ChoresManager) -> None:
    """0.1.2: points → tokens. Give existing entities their new IDs (values and history stay)."""
    reg = er.async_get(hass)
    for new_id, ent in [(renamed_entity_ids(m).get(e.unique_id), e)
                        for e in er.async_entries_for_config_entry(reg, m.entry.entry_id)]:
        if new_id and ent.entity_id != new_id and ent.entity_id.split(".")[1].startswith("family_chores_") \
                and not reg.async_get(new_id):
            reg.async_update_entity(ent.entity_id, new_entity_id=new_id)


def _make_child_devices(hass: HomeAssistant, m: ChoresManager) -> None:
    """Each child's device first, then its Chores device, linked to it ("Connected via")."""
    dev_reg = dr.async_get(hass)
    for slug, child in m.children.items():
        main = _get_or_create(dev_reg, m, child.subentry_id, child_device(m, slug))
        _get_or_create(dev_reg, m, child.subentry_id, child_chores_device(m, slug), via_device_id=main.id)


def _get_or_create(dev_reg: dr.DeviceRegistry, m: ChoresManager, subentry_id: str, info: dr.DeviceInfo,
                   via_device_id: str | None = None) -> dr.DeviceEntry:
    return dev_reg.async_get_or_create(
        config_entry_id=m.entry.entry_id, config_subentry_id=subentry_id,
        identifiers=info["identifiers"], name=info["name"], manufacturer=info["manufacturer"],
        model=info["model"], sw_version=info["sw_version"], entry_type=info["entry_type"],
        via_device_id=via_device_id)


def _cleanup(hass: HomeAssistant, m: ChoresManager) -> None:
    """Remove entities and devices whose child or chore no longer exists."""
    ent_reg = er.async_get(hass)
    keep = expected_unique_ids(m)
    for ent in er.async_entries_for_config_entry(ent_reg, m.entry.entry_id):
        if ent.unique_id not in keep:
            ent_reg.async_remove(ent.entity_id)
    dev_reg = dr.async_get(hass)
    keep_dev = expected_devices(m)
    for dev in dr.async_entries_for_config_entry(dev_reg, m.entry.entry_id):
        if not any(i[0] == DOMAIN and i[1] in keep_dev for i in dev.identifiers):
            dev_reg.async_remove_device(dev.id)


@callback
def _repairs(hass: HomeAssistant, m: ChoresManager) -> None:
    e = m.entry.entry_id
    # Old automations from the chores installer that would pay twice
    on = [s.entity_id for s in hass.states.async_all("automation")
          if s.attributes.get("id") in OLD_AUTOMATION_IDS and s.state == "on"]
    if on:
        ir.async_create_issue(hass, DOMAIN, f"old_automations_{e}", is_fixable=True,
                              severity=ir.IssueSeverity.WARNING, translation_key="old_automations",
                              translation_placeholders={"entities": ", ".join(on)},
                              data={"entry_id": e, "entities": on})
    else:
        ir.async_delete_issue(hass, DOMAIN, f"old_automations_{e}")
    problems = m.time_problems()
    if problems:
        ir.async_create_issue(hass, DOMAIN, f"time_order_{e}", is_fixable=True,
                              severity=ir.IssueSeverity.WARNING, translation_key=problems[0],
                              data={"entry_id": e})
    else:
        ir.async_delete_issue(hass, DOMAIN, f"time_order_{e}")
    if m.setting(SET_REQUIRE_APPROVAL) and m.children and not m.entry.options.get(OPT_APPROVERS):
        ir.async_create_issue(hass, DOMAIN, f"no_approvers_{e}", is_fixable=True,
                              severity=ir.IssueSeverity.WARNING, translation_key="no_approvers",
                              data={"entry_id": e})
    else:
        ir.async_delete_issue(hass, DOMAIN, f"no_approvers_{e}")


# ── Actions ─────────────────────────────────────────────────────────────
def _manager(hass: HomeAssistant) -> ChoresManager:
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        return entry.runtime_data
    raise ServiceValidationError("HA Family Chores isn't set up")


def _child(m: ChoresManager, value: str) -> str:
    try:
        return m.find_child(value)
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err


def _register_services(hass: HomeAssistant) -> None:
    async def pay_now(call: ServiceCall) -> None:
        await _manager(hass).async_payout(manual=True)

    async def send_approval(call: ServiceCall) -> None:
        await _manager(hass).async_send_approval()

    async def reset_today(call: ServiceCall) -> None:
        await _manager(hass).async_reset_today()

    async def adjust(call: ServiceCall) -> None:
        m = _manager(hass)
        child = _child(m, call.data["child"])
        fn = m.adjust_bank if call.service == "adjust_bank" else m.adjust_tokens
        try:
            fn(child, float(call.data["amount"]), call.data.get("reason") or "Adjusted")
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    async def transfer(call: ServiceCall) -> ServiceResponse:
        m = _manager(hass)
        child = _child(m, call.data["child"])
        try:
            if call.data.get("tokens") is not None and call.data.get("dollars") is not None:
                raise ValueError("Give tokens or dollars, not both")
            dollars = m.transfer(child, call.data.get("tokens"), call.data.get("reason") or "Transfer tokens action",
                                 dollars=call.data.get("dollars"))
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        return {"dollars": dollars, "bank": m.bank(child), "token_bank": m.token_bank(child)}

    async def get_history(call: ServiceCall) -> ServiceResponse:
        m = _manager(hass)
        child = _child(m, call.data["child"]) if call.data.get("child") else None
        return {"history": m.history(child, int(call.data.get("days", 30)))}

    hass.services.async_register(DOMAIN, "pay_now", pay_now)
    hass.services.async_register(DOMAIN, "send_approval", send_approval)
    hass.services.async_register(DOMAIN, "reset_today", reset_today)
    adjust_schema = vol.Schema({vol.Required("child"): cv.string, vol.Required("amount"): vol.Coerce(float),
                                vol.Optional("reason"): cv.string})
    hass.services.async_register(DOMAIN, "adjust_bank", adjust, schema=adjust_schema)
    hass.services.async_register(DOMAIN, "adjust_tokens", adjust, schema=adjust_schema)
    hass.services.async_register(
        DOMAIN, "transfer_tokens", transfer,
        schema=vol.Schema({vol.Required("child"): cv.string,
                           vol.Optional("tokens"): vol.All(vol.Coerce(float), vol.Range(min=0)),
                           vol.Optional("dollars"): vol.All(vol.Coerce(float), vol.Range(min=0)),
                           vol.Optional("reason"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(
        DOMAIN, "get_history", get_history,
        schema=vol.Schema({vol.Optional("child"): cv.string,
                           vol.Optional("days", default=30): vol.All(vol.Coerce(int), vol.Range(1, 365))}),
        supports_response=SupportsResponse.ONLY)
