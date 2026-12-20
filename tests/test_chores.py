"""Tests for HA Family Chores."""

from __future__ import annotations

import datetime as dt
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.ha_family_chores.const import DOMAIN

KIDS = [("Trustin", 14), ("Faith", 12)]


def sub(kind, data, title):
    return {"subentry_type": kind, "data": data, "title": title, "unique_id": f"{kind}_{data['slug']}"}


KITCHEN = {"name": "Kitchen", "slug": "kitchen", "icon": "mdi:stove", "weight": 2}
MAKE_BED = {"name": "Make Bed", "slug": "make_bed", "icon": "mdi:bed", "weight": 1, "kids": ["all"]}
MOW = {"name": "Mow Lawn", "slug": "mow_lawn", "icon": "mdi:mower", "weight": 3, "kids": ["trustin"]}


def children():
    return [
        sub("child", {"name": "Trustin", "slug": "trustin", "rate_cents": 14, "start_bank": 10}, "Trustin"),
        sub("child", {"name": "Faith", "slug": "faith", "rate_cents": 12, "start_bank": 0}, "Faith"),
    ]


def base_subs():
    return children() + [
        {"subentry_type": "general_chores", "data": {"chores": [KITCHEN]}, "title": "General Chores",
         "unique_id": "general_chores"},
        {"subentry_type": "kid_chores", "data": {"chores": [MAKE_BED, MOW]}, "title": "Kid Chores",
         "unique_id": "kid_chores"},
    ]


def old_subs():
    """The 0.1.0 layout: one subentry per chore."""
    return children() + [sub("general_chore", KITCHEN, "Kitchen"), sub("kid_chore", MAKE_BED, "Make Bed"),
                         sub("kid_chore", MOW, "Mow Lawn")]


def fixed(entry, kind):
    return next(s for s in entry.subentries.values() if s.subentry_type == kind)


async def chore_flow(hass, entry, kind, step, first=None, second=None):
    """Open the fixed entry's gear, pick a menu item and fill in its form(s)."""
    r = await hass.config_entries.subentries.async_init(
        (entry.entry_id, kind),
        context={"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": fixed(entry, kind).subentry_id})
    assert r["type"] is FlowResultType.MENU
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"next_step_id": step})
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], first)
    if second is not None:
        r = await hass.config_entries.subentries.async_configure(r["flow_id"], second)
    await hass.async_block_till_done()
    return r


async def setup(hass: HomeAssistant, options=None, subs=None, data=None) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", data=data or {}, options=options or {},
                            subentries_data=base_subs() if subs is None else subs)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def val(hass, eid):
    return hass.states.get(eid).state


async def turn(hass, eid, on=True):
    await hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": eid}, blocking=True)


# ── Entities and maths ─────────────────────────────────────────────────
async def test_entities_and_points(hass: HomeAssistant) -> None:
    await setup(hass)
    for eid in ("switch.family_chores_general_kitchen", "number.family_chores_general_kitchen_weight",
                "switch.family_chores_trustin_make_bed", "switch.family_chores_faith_make_bed",
                "switch.family_chores_trustin_mow_lawn", "number.family_chores_trustin_rate",
                "number.family_chores_trustin_bank", "number.family_chores_trustin_token_bank",
                "number.family_chores_trustin_extra_tokens", "sensor.family_chores_trustin_tokens_today",
                "sensor.family_chores_trustin_earnings_today", "sensor.family_chores_trustin_total",
                "time.family_chores_approval_time", "time.family_chores_payout_time",
                "switch.family_chores_only_notify_when_needed", "switch.family_chores_reminder",
                "number.family_chores_reminder_minutes", "button.family_chores_pay_now",
                "sensor.family_chores_status", "sensor.family_chores_general_tokens_today"):
        assert hass.states.get(eid), eid
    assert hass.states.get("switch.family_chores_faith_mow_lawn") is None
    assert val(hass, "number.family_chores_trustin_bank") == "10.0"
    assert val(hass, "number.family_chores_trustin_rate") == "0.14"
    assert val(hass, "switch.family_chores_only_notify_when_needed") == "on"
    assert hass.states.get("switch.family_chores_trustin_make_bed").attributes["tokens"] == 1

    await turn(hass, "switch.family_chores_general_kitchen")
    await turn(hass, "switch.family_chores_trustin_make_bed")
    await turn(hass, "switch.family_chores_trustin_mow_lawn")
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_extra_tokens",
                                                           "value": 2}, blocking=True)
    await hass.async_block_till_done()
    assert float(val(hass, "sensor.family_chores_general_tokens_today")) == 2
    assert float(val(hass, "sensor.family_chores_trustin_tokens_today")) == 8      # 2 + 1 + 3 + 2
    assert float(val(hass, "sensor.family_chores_trustin_earnings_today")) == 1.12
    assert float(val(hass, "sensor.family_chores_faith_tokens_today")) == 2       # general only
    assert float(val(hass, "sensor.family_chores_trustin_total")) == 11.12          # 10 + 8 × 0.14
    assert float(val(hass, "sensor.family_chores_trustin_token_bank_value")) == 0

    dev = dr.async_get(hass)
    ours = [d for d in dev.devices if any(i[0] == DOMAIN for i in d.identifiers)]
    assert {d.name for d in ours} == {"HA Family Chores", "General Chores", "Kid Chores", "Trustin", "Faith",
                                      "Trustin Chores", "Faith Chores"}
    assert hass.states.get("sensor.family_chores_kid_chores").attributes["Mow Lawn"] == ["Trustin"]
    assert hass.states.get("switch.family_chores_trustin_make_bed").name == "Trustin Chores Make Bed"


# ── Nightly flow ───────────────────────────────────────────────────────
async def _at(hass, freezer, hhmmss):
    h, mi, s = (int(x) for x in hhmmss.split(":"))
    now = dt_util.now().replace(hour=h, minute=mi, second=s, microsecond=0)
    freezer.move_to(now)
    async_fire_time_changed(hass, now)
    await hass.async_block_till_done()


async def _phone(hass, name="kaleb_phone"):
    """A fake companion-app device with its notify service."""
    entry = MockConfigEntry(domain="mobile_app", data={"device_name": name, "user_id": "u1"})
    entry.add_to_hass(hass)
    d = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mobile_app", name)},
                                               name=name)
    return d.id, async_mock_service(hass, "notify", f"mobile_app_{name}")


@pytest.fixture
def morning(freezer: FrozenDateTimeFactory):
    freezer.move_to(dt_util.now().replace(hour=8, minute=0, second=0, microsecond=0))
    return freezer


async def test_approved_then_paid(hass: HomeAssistant, morning) -> None:
    dev_id, calls = await _phone(hass)
    await setup(hass, options={"approvers": [dev_id]})
    await turn(hass, "switch.family_chores_trustin_make_bed")
    await _at(hass, morning, "20:00:00")
    assert val(hass, "sensor.family_chores_status") == "approval_sent"
    assert len(calls) == 1
    msg = calls[0].data
    assert "Trustin $0.14" in msg["message"] and "Faith $0.00" in msg["message"]
    yes = msg["data"]["actions"][0]["action"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": yes})
    await hass.async_block_till_done()
    assert val(hass, "switch.family_chores_approved_today") == "on"
    assert val(hass, "sensor.family_chores_status") == "approved"
    await _at(hass, morning, "21:00:00")
    assert val(hass, "number.family_chores_trustin_bank") == "10.0"
    assert val(hass, "number.family_chores_trustin_token_bank") == "1.0"
    assert val(hass, "switch.family_chores_trustin_make_bed") == "off"
    assert val(hass, "sensor.family_chores_status") == "paid"
    assert val(hass, "switch.family_chores_approved_today") == "off"


async def test_declined_skips_and_clears(hass: HomeAssistant, morning) -> None:
    dev_id, calls = await _phone(hass)
    await setup(hass, options={"approvers": [dev_id]})
    await turn(hass, "switch.family_chores_trustin_make_bed")
    await _at(hass, morning, "20:00:00")
    no = calls[0].data["data"]["actions"][1]["action"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": no})
    await hass.async_block_till_done()
    assert val(hass, "sensor.family_chores_status") == "declined"
    await _at(hass, morning, "21:00:00")
    assert val(hass, "number.family_chores_trustin_bank") == "10.0"
    assert val(hass, "switch.family_chores_trustin_make_bed") == "off"
    assert hass.states.get("sensor.family_chores_last_payout").attributes["reason"] == "declined"


async def test_no_answer_reminder_then_skip(hass: HomeAssistant, morning) -> None:
    dev_id, calls = await _phone(hass)
    await setup(hass, options={"approvers": [dev_id]})
    await turn(hass, "switch.family_chores_trustin_make_bed")
    await _at(hass, morning, "20:00:00")
    await _at(hass, morning, "20:45:00")                     # 15 min before payout
    assert val(hass, "sensor.family_chores_status") == "reminder_sent"
    assert calls[-1].data["title"].startswith("Reminder")
    await _at(hass, morning, "21:00:00")
    assert val(hass, "number.family_chores_trustin_bank") == "10.0"
    assert hass.states.get("sensor.family_chores_last_payout").attributes["reason"] == "not approved"


async def test_only_notify_when_needed(hass: HomeAssistant, morning) -> None:
    dev_id, calls = await _phone(hass)
    await setup(hass, options={"approvers": [dev_id]})
    await _at(hass, morning, "20:00:00")
    assert not [c for c in calls if c.data.get("message") != "clear_notification"]
    assert val(hass, "sensor.family_chores_status") == "nothing_to_approve"
    await _at(hass, morning, "20:45:00")
    assert not [c for c in calls if c.data.get("message") != "clear_notification"]   # no reminder either
    # Off: asks every night even at $0.00
    await turn(hass, "switch.family_chores_only_notify_when_needed", False)
    morning.move_to(dt_util.now() + dt.timedelta(hours=4))
    await _at(hass, morning, "20:00:00")
    assert any(c.data.get("title") == "Chore Approval Needed" for c in calls)


async def test_extra_points_count_as_needed(hass: HomeAssistant, morning) -> None:
    dev_id, calls = await _phone(hass)
    await setup(hass, options={"approvers": [dev_id]})
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_faith_extra_tokens",
                                                           "value": 1}, blocking=True)
    await _at(hass, morning, "20:00:00")
    assert val(hass, "sensor.family_chores_status") == "approval_sent"


async def test_no_approval_required(hass: HomeAssistant, morning) -> None:
    await setup(hass)
    await turn(hass, "switch.family_chores_require_approval", False)
    await turn(hass, "switch.family_chores_general_kitchen")
    await _at(hass, morning, "21:00:00")
    assert val(hass, "number.family_chores_trustin_token_bank") == "2.0"
    assert val(hass, "number.family_chores_faith_token_bank") == "2.0"
    assert val(hass, "number.family_chores_faith_extra_tokens") == "0.0"


async def test_auto_payout_off(hass: HomeAssistant, morning) -> None:
    await setup(hass)
    await turn(hass, "switch.family_chores_require_approval", False)
    await turn(hass, "switch.family_chores_auto_payout", False)
    await turn(hass, "switch.family_chores_general_kitchen")
    await _at(hass, morning, "21:00:00")
    assert val(hass, "number.family_chores_trustin_bank") == "10.0"
    assert val(hass, "switch.family_chores_general_kitchen") == "on"


async def test_missed_payout_today_runs_on_start(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.now().replace(hour=8, minute=0, second=0, microsecond=0))
    entry = await setup(hass)
    await turn(hass, "switch.family_chores_require_approval", False)
    await turn(hass, "switch.family_chores_general_kitchen")
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.move_to(dt_util.now().replace(hour=22))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert val(hass, "number.family_chores_trustin_token_bank") == "2.0"


async def test_missed_day_is_skipped(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.now().replace(hour=8, minute=0, second=0, microsecond=0))
    entry = await setup(hass)
    await turn(hass, "switch.family_chores_require_approval", False)
    await turn(hass, "switch.family_chores_general_kitchen")
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.move_to(dt_util.now() + dt.timedelta(days=1))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert val(hass, "number.family_chores_trustin_bank") == "10.0"
    assert val(hass, "switch.family_chores_general_kitchen") == "off"
    assert "offline" in hass.states.get("sensor.family_chores_last_payout").attributes["reason"]


# ── Buttons and actions ────────────────────────────────────────────────
async def test_pay_now_and_adjust(hass: HomeAssistant) -> None:
    await setup(hass)
    await turn(hass, "switch.family_chores_require_approval", False)
    await turn(hass, "switch.family_chores_faith_make_bed")
    await hass.services.async_call("button", "press", {"entity_id": "button.family_chores_pay_now"}, blocking=True)
    assert val(hass, "number.family_chores_faith_token_bank") == "1.0"
    await hass.services.async_call(DOMAIN, "adjust_bank", {"child": "trustin", "amount": -4, "reason": "store"},
                                   blocking=True)
    assert val(hass, "number.family_chores_trustin_bank") == "6.0"
    with pytest.raises(Exception):
        await hass.services.async_call(DOMAIN, "adjust_bank", {"child": "Faith", "amount": -5}, blocking=True)
    res = await hass.services.async_call(DOMAIN, "get_history", {"child": "Trustin"}, blocking=True,
                                         return_response=True)
    assert any(h.get("detail") == "store" for h in res["history"])


async def test_bank_edit_records_history(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_bank",
                                                           "value": 25}, blocking=True)
    h = entry.runtime_data.data["history"][-1]
    assert h["what"] == "adjust_bank" and h["amount"] == 15


# ── Add / delete ───────────────────────────────────────────────────────
async def test_add_child_gets_all_kid_chores(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await hass.config_entries.subentries.async_init((entry.entry_id, "child"),
                                                        context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"name": "Hope", "rate_cents": 10,
                                                                            "start_bank": 0})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get("switch.family_chores_hope_make_bed")
    assert hass.states.get("switch.family_chores_hope_mow_lawn") is None
    # Duplicate name
    r = await hass.config_entries.subentries.async_init((entry.entry_id, "child"),
                                                        context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"name": "hope", "rate_cents": 10,
                                                                            "start_bank": 0})
    assert r["errors"] == {"name": "already_exists"}


async def test_add_kid_chore_for_picked_kids(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await chore_flow(hass, entry, "kid_chores", "add",
                         {"name": "Feed Dog", "icon": "mdi:dog", "weight": 2, "kids": ["faith"]})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful"
    assert hass.states.get("switch.family_chores_faith_feed_dog")
    assert hass.states.get("switch.family_chores_trustin_feed_dog") is None
    assert val(hass, "number.family_chores_faith_feed_dog_weight") == "2.0"
    # Same name again
    r = await chore_flow(hass, entry, "kid_chores", "add", {"name": "feed dog", "weight": 1, "kids": ["all"]})
    assert r["errors"] == {"name": "already_exists"}


async def test_add_and_remove_general_chore(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await chore_flow(hass, entry, "general_chores", "add", {"name": "Playroom", "icon": "mdi:slide", "weight": 1})
    assert hass.states.get("switch.family_chores_general_playroom")
    await chore_flow(hass, entry, "general_chores", "remove", {"chore": "playroom"})
    assert er.async_get(hass).async_get("switch.family_chores_general_playroom") is None
    assert hass.states.get("switch.family_chores_general_kitchen")


async def test_untick_kid_and_remove_chore(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await chore_flow(hass, entry, "kid_chores", "edit", {"chore": "make_bed"},
                     {"name": "Make Bed", "icon": "mdi:bed", "kids": ["trustin"]})
    ent = er.async_get(hass)
    assert ent.async_get("switch.family_chores_faith_make_bed") is None
    assert hass.states.get("switch.family_chores_trustin_make_bed")
    await chore_flow(hass, entry, "kid_chores", "remove", {"chore": "make_bed"})
    assert ent.async_get("switch.family_chores_trustin_make_bed") is None


async def test_rename_keeps_entity_id(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await chore_flow(hass, entry, "general_chores", "edit", {"chore": "kitchen"},
                     {"name": "Kitchen & Counters", "icon": "mdi:stove"})
    assert hass.states.get("switch.family_chores_general_kitchen").name == "General Chores Kitchen & Counters"


async def test_each_device_under_one_entry(hass: HomeAssistant) -> None:
    """HA lists a device under one subentry only — every device must belong to exactly one."""
    entry = await setup(hass)
    await chore_flow(hass, entry, "general_chores", "add", {"name": "Playroom", "weight": 1})
    await chore_flow(hass, entry, "kid_chores", "add", {"name": "Reading", "weight": 1, "kids": ["trustin"]})
    for d in dr.async_get(hass).devices:
        if any(i[0] == DOMAIN for i in d.identifiers):
            assert d.config_subentry_id is not None, d.name
    kinds = {fixed(entry, "general_chores").subentry_id: "General Chores",
             fixed(entry, "kid_chores").subentry_id: "Kid Chores"}
    kinds |= {s.subentry_id: s.data["name"] for s in entry.subentries.values() if s.subentry_type == "child"}
    kinds[fixed(entry, "general_settings").subentry_id] = "HA Family Chores"
    for d in dr.async_get(hass).devices:
        sub_id = d.config_subentry_id
        if sub_id:
            assert d.name in (kinds[sub_id], f"{kinds[sub_id]} Chores")


async def test_fixed_entries_made_and_add_button_aborts(hass: HomeAssistant) -> None:
    entry = await setup(hass, subs=[])
    assert fixed(entry, "general_chores") and fixed(entry, "kid_chores")
    r = await hass.config_entries.subentries.async_init((entry.entry_id, "kid_chores"),
                                                        context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"


async def test_migrates_010_layout(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", subentries_data=old_subs())
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await turn(hass, "switch.family_chores_trustin_mow_lawn")
    assert {s.subentry_type for s in entry.subentries.values()} == {"child", "general_settings", "general_chores",
                                                                    "kid_chores"}
    assert [c["slug"] for c in fixed(entry, "kid_chores").data["chores"]] == ["make_bed", "mow_lawn"]
    assert hass.states.get("switch.family_chores_general_kitchen")
    assert val(hass, "switch.family_chores_trustin_mow_lawn") == "on"
    for d in dr.async_get(hass).devices:
        if any(i[0] == DOMAIN for i in d.identifiers):
            assert d.config_subentry_id is not None, d.name


async def test_migration_keeps_registry_entries(hass: HomeAssistant) -> None:
    """A 0.1.0 install upgraded in place keeps its entity registry entries (and their IDs)."""
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", subentries_data=old_subs())
    entry.add_to_hass(hass)
    ent = er.async_get(hass)
    old = {s.data.get("slug"): s.subentry_id for s in entry.subentries.values()}
    reg = ent.async_get_or_create("switch", DOMAIN, f"{entry.entry_id}_k:mow_lawn:trustin_switch",
                                  config_entry=entry, config_subentry_id=old["mow_lawn"],
                                  suggested_object_id="family_chores_trustin_mow_lawn")
    ent.async_update_entity(reg.entity_id, name="Mow the lawn")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    after = ent.async_get("switch.family_chores_trustin_mow_lawn")
    assert after and after.name == "Mow the lawn"
    assert after.config_subentry_id == next(s.subentry_id for s in entry.subentries.values()
                                            if s.data.get("slug") == "trustin")


async def test_delete_child_archives(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    sub_id = next(s.subentry_id for s in entry.subentries.values() if s.data["slug"] == "trustin")
    hass.config_entries.async_remove_subentry(entry, sub_id)
    await hass.async_block_till_done()
    ent = er.async_get(hass)
    assert ent.async_get("switch.family_chores_trustin_make_bed") is None
    assert ent.async_get("number.family_chores_trustin_bank") is None
    devs = [d for d in dr.async_get(hass).devices if d.name == "Trustin"]
    assert not devs
    archive = entry.runtime_data.data["archive"]
    assert archive[-1]["name"] == "Trustin" and archive[-1]["bank"] == 10


async def test_values_survive_reload(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_rate",
                                                           "value": 0.2}, blocking=True)
    await turn(hass, "switch.family_chores_general_kitchen")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert val(hass, "number.family_chores_trustin_rate") == "0.2"
    assert val(hass, "switch.family_chores_general_kitchen") == "on"


# ── Setup flow + import ────────────────────────────────────────────────
async def test_setup_without_old_helpers(hass: HomeAssistant) -> None:
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get("button.family_chores_pay_now")


async def test_import_from_helpers(hass: HomeAssistant) -> None:
    s = hass.states.async_set
    for kid, name in (("trustin", "Trustin"), ("faith", "Faith")):
        s(f"input_number.chores_{kid}_bank", "12.5" if kid == "trustin" else "3", {"friendly_name": f"{name} Bank"})
        s(f"input_number.chores_{kid}_rate", "0.14", {})
        s(f"input_number.chores_{kid}_tokens", "40", {})
        s(f"input_number.chores_{kid}_extra", "0", {})
        s(f"input_boolean.chores_{kid}_make_bed", "off", {"friendly_name": f"{name} Make Bed", "icon": "mdi:bed"})
        s(f"input_number.chores_{kid}_make_bed_weight", "3" if kid == "trustin" else "1", {})
    s("input_boolean.chores_trustin_mow_lawn", "off", {"friendly_name": "Trustin Mow Lawn"})
    s("input_boolean.chores_general_kitchen", "off", {"friendly_name": "Kitchen", "icon": "mdi:stove"})
    s("input_number.chores_general_kitchen_weight", "2", {})
    s("input_datetime.chores_payout_time", "20:30:00", {})
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["step_id"] == "import_old"
    assert r["description_placeholders"]["bank"] == "15.50"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"import_old": True})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert val(hass, "number.family_chores_trustin_bank") == "12.5"
    assert val(hass, "number.family_chores_trustin_token_bank") == "40.0"
    assert val(hass, "number.family_chores_trustin_make_bed_weight") == "3.0"
    assert val(hass, "number.family_chores_faith_make_bed_weight") == "1.0"
    assert hass.states.get("switch.family_chores_trustin_mow_lawn")
    assert hass.states.get("switch.family_chores_faith_mow_lawn") is None
    assert val(hass, "number.family_chores_general_kitchen_weight") == "2.0"
    assert val(hass, "time.family_chores_payout_time") == "20:30:00"
    assert val(hass, "number.family_chores_trustin_rate") == "0.14"


# ── Repairs ────────────────────────────────────────────────────────────
async def test_repairs(hass: HomeAssistant) -> None:
    hass.states.async_set("automation.chores_nightly_payout", "on", {"id": "chores_nightly_payout"})
    entry = await setup(hass)
    reg = ir.async_get(hass)
    assert reg.async_get_issue(DOMAIN, f"old_automations_{entry.entry_id}")
    assert reg.async_get_issue(DOMAIN, f"no_approvers_{entry.entry_id}")
    await hass.services.async_call("time", "set_value", {"entity_id": "time.family_chores_approval_time",
                                                         "time": "22:00:00"}, blocking=True)
    await hass.async_block_till_done()
    assert reg.async_get_issue(DOMAIN, f"time_order_{entry.entry_id}")


async def test_options_flow(hass: HomeAssistant) -> None:
    dev_id, _ = await _phone(hass)
    entry = await setup(hass)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] is FlowResultType.MENU and r["menu_options"] == ["schedule", "notifications"]
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "notifications"})
    assert r["description_placeholders"]["phones_note"] == ""
    r = await hass.config_entries.options.async_configure(r["flow_id"], {
        "approvers": [dev_id], "answer_recipients": [], "title": "Chores?", "message": "{totals} ok?",
        "summary": True})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["approvers"] == [dev_id]
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"no_approvers_{entry.entry_id}")


# ── Transfers ──────────────────────────────────────────────────────────
async def test_transfer_button_and_action(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    m = entry.runtime_data
    m.adjust_tokens("trustin", 50, "test")
    await hass.async_block_till_done()
    assert float(val(hass, "sensor.family_chores_trustin_token_bank_value")) == 7.0
    await hass.services.async_call("select", "select_option", {"entity_id": "select.family_chores_trustin_transfer_in",
                                                               "option": "Tokens"}, blocking=True)
    # Nothing set yet
    with pytest.raises(Exception):
        await hass.services.async_call("button", "press", {"entity_id": "button.family_chores_trustin_transfer_to_bank"},
                                       blocking=True)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_transfer_amount",
                                                           "value": 20}, blocking=True)
    await hass.services.async_call("button", "press", {"entity_id": "button.family_chores_trustin_transfer_to_bank"},
                                   blocking=True)
    assert val(hass, "number.family_chores_trustin_bank") == "12.8"            # 10 + 20 × 0.14
    assert val(hass, "number.family_chores_trustin_token_bank") == "30.0"
    assert val(hass, "number.family_chores_trustin_transfer_amount") == "0.0"
    # Too many
    with pytest.raises(Exception):
        await hass.services.async_call(DOMAIN, "transfer_tokens", {"child": "Trustin", "tokens": 31}, blocking=True)
    # All of it
    res = await hass.services.async_call(DOMAIN, "transfer_tokens", {"child": "Trustin"}, blocking=True,
                                         return_response=True)
    assert res == {"dollars": 4.2, "bank": 17.0, "token_bank": 0.0}
    assert m.data["history"][-1]["what"] == "transfer"


async def test_payout_goes_to_token_bank_not_bank(hass: HomeAssistant, morning) -> None:
    dev_id, calls = await _phone(hass)
    await setup(hass, options={"approvers": [dev_id], "summary": True})
    await turn(hass, "switch.family_chores_trustin_mow_lawn")
    await _at(hass, morning, "20:00:00")
    assert "Trustin $0.42" in calls[0].data["message"]                     # notification in dollars
    hass.bus.async_fire("mobile_app_notification_action", {"action": calls[0].data["data"]["actions"][0]["action"]})
    await hass.async_block_till_done()
    await _at(hass, morning, "21:00:00")
    assert val(hass, "number.family_chores_trustin_bank") == "10.0"
    assert val(hass, "number.family_chores_trustin_token_bank") == "3.0"
    assert any("3 tokens ($0.42)" in c.data.get("message", "") for c in calls)


async def test_renames_011_entity_ids(hass: HomeAssistant) -> None:
    """0.1.1 IDs (points/weight/tokens) are renamed to the token names, keeping registry entries."""
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", subentries_data=base_subs())
    entry.add_to_hass(hass)
    ent = er.async_get(hass)
    e = entry.entry_id
    trustin = next(s.subentry_id for s in entry.subentries.values() if s.data.get("slug") == "trustin")
    general = fixed(entry, "general_chores").subentry_id
    old = {
        (f"{e}_trustin_tokens", "number", trustin): "family_chores_trustin_tokens",
        (f"{e}_trustin_points", "sensor", trustin): "family_chores_trustin_points_today",
        (f"{e}_trustin_extra", "number", trustin): "family_chores_trustin_extra_points",
        (f"{e}_k:make_bed:trustin_weight", "number", trustin): "family_chores_trustin_make_bed_weight",
        (f"{e}_g:kitchen_weight", "number", general): "family_chores_general_kitchen_weight",
        (f"{e}_general_points", "sensor", general): "family_chores_general_points",
    }
    for (uid, dom, sub_id), obj in old.items():
        ent.async_get_or_create(dom, DOMAIN, uid, config_entry=entry, config_subentry_id=sub_id,
                                suggested_object_id=obj)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for eid in ("number.family_chores_trustin_token_bank", "sensor.family_chores_trustin_tokens_today",
                "number.family_chores_trustin_extra_tokens", "number.family_chores_trustin_make_bed_weight",
                "number.family_chores_general_kitchen_weight", "sensor.family_chores_general_tokens_today"):
        assert ent.async_get(eid), eid
        assert hass.states.get(eid), eid
    for obj in old.values():
        if obj.endswith("_weight"):
            continue          # 0.1.1 already used _weight, and 0.1.4 went back to it
        assert ent.async_get(f"number.{obj}") is None and ent.async_get(f"sensor.{obj}") is None


# ── 0.1.3 ──────────────────────────────────────────────────────────────
async def test_transfer_in_dollars_rounds_tokens_up(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    m = entry.runtime_data
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_rate",
                                                           "value": 0.0975}, blocking=True)
    m.adjust_tokens("trustin", 200, "test")
    await hass.async_block_till_done()
    assert val(hass, "select.family_chores_trustin_transfer_in") == "Dollars"           # default
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_transfer_amount",
                                                           "value": 10}, blocking=True)
    prev = hass.states.get("sensor.family_chores_trustin_transfer_preview")
    assert prev.state == "103" and prev.attributes["unit_of_measurement"] == "tokens"
    assert prev.attributes["enough_tokens"] is True and prev.attributes["bank_after"] == 20.0
    await hass.services.async_call("button", "press", {"entity_id": "button.family_chores_trustin_transfer_to_bank"},
                                   blocking=True)
    assert val(hass, "number.family_chores_trustin_bank") == "20.0"                      # exactly $10 more
    assert val(hass, "number.family_chores_trustin_token_bank") == "97.0"                # 200 − 103
    # Not enough tokens: refused, nothing changes
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_transfer_amount",
                                                           "value": 50}, blocking=True)
    assert hass.states.get("sensor.family_chores_trustin_transfer_preview").attributes["enough_tokens"] is False
    with pytest.raises(Exception):
        await hass.services.async_call("button", "press",
                                       {"entity_id": "button.family_chores_trustin_transfer_to_bank"}, blocking=True)
    assert val(hass, "number.family_chores_trustin_bank") == "20.0"
    # Action with dollars
    res = await hass.services.async_call(DOMAIN, "transfer_tokens", {"child": "trustin", "dollars": 1},
                                         blocking=True, return_response=True)
    assert res == {"dollars": 1.0, "bank": 21.0, "token_bank": 86.0}                    # 11 tokens taken
    assert any(h.get("what") == "transfer" and h.get("tokens") == 103 and h.get("amount") == 10
               for h in m.data["history"])


async def test_preview_in_tokens_mode_and_mode_switch_resets(hass: HomeAssistant) -> None:
    await setup(hass)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_transfer_amount",
                                                           "value": 3.5}, blocking=True)
    await hass.services.async_call("select", "select_option", {"entity_id": "select.family_chores_trustin_transfer_in",
                                                               "option": "Tokens"}, blocking=True)
    assert val(hass, "number.family_chores_trustin_transfer_amount") == "0.0"
    assert hass.states.get("number.family_chores_trustin_transfer_amount").attributes["step"] == 1
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_transfer_amount",
                                                           "value": 50}, blocking=True)
    prev = hass.states.get("sensor.family_chores_trustin_transfer_preview")
    assert float(prev.state) == 7.0 and prev.attributes["unit_of_measurement"] == "$"


async def test_limits_and_no_units(hass: HomeAssistant) -> None:
    await setup(hass)
    w = hass.states.get("number.family_chores_trustin_mow_lawn_weight")
    assert w.attributes["max"] == 1000 and "unit_of_measurement" not in w.attributes
    assert hass.states.get("number.family_chores_trustin_extra_tokens").attributes["max"] == 1000
    for eid in ("number.family_chores_trustin_bank", "number.family_chores_trustin_token_bank",
                "number.family_chores_trustin_rate", "number.family_chores_general_kitchen_weight",
                "number.family_chores_reminder_minutes", "number.family_chores_trustin_transfer_amount"):
        assert "unit_of_measurement" not in hass.states.get(eid).attributes, eid
    assert hass.states.get("sensor.family_chores_trustin_tokens_today").attributes["unit_of_measurement"] == "tokens"
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_trustin_mow_lawn_weight",
                                                           "value": 150}, blocking=True)
    assert val(hass, "number.family_chores_trustin_mow_lawn_weight") == "150.0"


async def test_two_devices_per_child(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    dev = dr.async_get(hass)
    ent = er.async_get(hass)
    money = dev.async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_child_trustin"), entry.entry_id)
    chores = dev.async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_child_trustin_chores"), entry.entry_id)
    assert money.name == "Trustin" and chores.name == "Trustin Chores"
    assert chores.via_device_id == money.id
    on_chores = {"switch.family_chores_trustin_make_bed", "number.family_chores_trustin_make_bed_weight",
                 "number.family_chores_trustin_extra_tokens", "sensor.family_chores_trustin_tokens_today"}
    on_money = {"number.family_chores_trustin_bank", "number.family_chores_trustin_token_bank",
                "select.family_chores_trustin_transfer_in", "number.family_chores_trustin_transfer_amount",
                "button.family_chores_trustin_transfer_to_bank", "sensor.family_chores_trustin_transfer_preview",
                "number.family_chores_trustin_rate", "sensor.family_chores_trustin_earnings_today"}
    for eid in on_chores:
        assert ent.async_get(eid).device_id == chores.id, eid
    for eid in on_money:
        assert ent.async_get(eid).device_id == money.id, eid
    child_sub = next(s.subentry_id for s in entry.subentries.values() if s.data.get("slug") == "trustin")
    assert dev.async_get(chores.id).config_subentry_id == child_sub
    # Deleting the child removes both
    hass.config_entries.async_remove_subentry(entry, child_sub)
    await hass.async_block_till_done()
    assert dev.async_get(money.id) is None and dev.async_get(chores.id) is None


async def test_chore_entities_move_to_chores_device_on_upgrade(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", subentries_data=base_subs())
    entry.add_to_hass(hass)
    dev = dr.async_get(hass)
    ent = er.async_get(hass)
    trustin = next(s.subentry_id for s in entry.subentries.values() if s.data.get("slug") == "trustin")
    old_dev = dev.async_get_or_create(config_entry_id=entry.entry_id, config_subentry_id=trustin,
                                      identifiers={(DOMAIN, f"{entry.entry_id}_child_trustin")}, name="Trustin")
    ent.async_get_or_create("switch", DOMAIN, f"{entry.entry_id}_k:make_bed:trustin_switch", config_entry=entry,
                            config_subentry_id=trustin, device_id=old_dev.id,
                            suggested_object_id="family_chores_trustin_make_bed")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    chores = dev.async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_child_trustin_chores"), entry.entry_id)
    assert ent.async_get("switch.family_chores_trustin_make_bed").device_id == chores.id


async def _fix(hass, issue_id, user_input):
    from homeassistant.components.repairs import repairs_flow_manager
    from homeassistant.setup import async_setup_component
    assert await async_setup_component(hass, "repairs", {})
    flow = repairs_flow_manager(hass)
    r = await flow.async_init(DOMAIN, data={"issue_id": issue_id})
    assert r["type"] is FlowResultType.FORM, r
    return await flow.async_configure(r["flow_id"], user_input)


async def test_fix_no_approvers(hass: HomeAssistant) -> None:
    dev_id, _ = await _phone(hass)
    entry = await setup(hass)
    issue = f"no_approvers_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue).is_fixable
    r = await _fix(hass, issue, {"approvers": [], "answer_recipients": [], "no_approval": False})
    assert r["errors"] == {"base": "pick_phones"}
    r = await _flows(hass).async_configure(r["flow_id"], {"approvers": [dev_id], "answer_recipients": [],
                                                                  "no_approval": False})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert entry.options["approvers"] == [dev_id]
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None


async def test_fix_no_approval_required(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await _fix(hass, f"no_approvers_{entry.entry_id}", {"no_approval": True})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert val(hass, "switch.family_chores_require_approval") == "off"
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"no_approvers_{entry.entry_id}") is None


async def test_fix_old_automations(hass: HomeAssistant) -> None:
    hass.states.async_set("automation.chores_nightly_payout", "on", {"id": "chores_nightly_payout"})
    calls = async_mock_service(hass, "automation", "turn_off")
    entry = await setup(hass)
    r = await _fix(hass, f"old_automations_{entry.entry_id}", {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert calls[0].data["entity_id"] == ["automation.chores_nightly_payout"]


async def test_fix_times(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await hass.services.async_call("time", "set_value", {"entity_id": "time.family_chores_approval_time",
                                                         "time": "22:00:00"}, blocking=True)
    await hass.async_block_till_done()
    issue = f"time_order_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue)
    r = await _fix(hass, issue, {"approval_time": "22:00:00", "payout_time": "21:00:00", "reminder_minutes": 15})
    assert r["errors"] == {"base": "approval_after_payout"}
    r = await _flows(hass).async_configure(r["flow_id"], {"approval_time": "20:00:00",
                                                                  "payout_time": "21:00:00", "reminder_minutes": 90})
    assert r["errors"] == {"base": "reminder_out_of_range"}
    r = await _flows(hass).async_configure(r["flow_id"], {"approval_time": "19:30:00",
                                                                  "payout_time": "21:15:00", "reminder_minutes": 30})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert val(hass, "time.family_chores_payout_time") == "21:15:00"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None


def _flows(hass):
    from homeassistant.components.repairs import repairs_flow_manager
    return repairs_flow_manager(hass)


# ── 0.1.4 ──────────────────────────────────────────────────────────────
async def test_rows_titles_and_settings_row(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    titles = sorted(s.title for s in entry.subentries.values())
    assert titles == ["1. General Settings", "2. General Chores", "3. Kid Chores", "Kid 1 Trustin", "Kid 2 Faith"]
    dev = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_settings"), entry.entry_id)
    settings_sub = fixed(entry, "general_settings").subentry_id
    assert dev.config_subentry_id == settings_sub
    assert er.async_get(hass).async_get("button.family_chores_pay_now").config_subentry_id == settings_sub


async def test_settings_row_moves_old_settings_device(hass: HomeAssistant) -> None:
    """An 0.1.3 install: settings device and entities in the main entry move into 1. General Settings."""
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", subentries_data=base_subs())
    entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
                                                 identifiers={(DOMAIN, f"{entry.entry_id}_settings")},
                                                 name="HA Family Chores")
    er.async_get(hass).async_get_or_create("button", DOMAIN, f"{entry.entry_id}_pay_now", config_entry=entry,
                                           device_id=dev.id, suggested_object_id="family_chores_pay_now")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    settings_sub = fixed(entry, "general_settings").subentry_id
    assert dr.async_get(hass).async_get(dev.id).config_subentry_id == settings_sub
    assert er.async_get(hass).async_get("button.family_chores_pay_now").config_subentry_id == settings_sub


async def test_settings_row_gear_sets_notifications(hass: HomeAssistant) -> None:
    dev_id, _ = await _phone(hass)
    entry = await setup(hass)
    r = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "general_settings"),
        context={"source": config_entries.SOURCE_RECONFIGURE,
                 "subentry_id": fixed(entry, "general_settings").subentry_id})
    assert r["type"] is FlowResultType.MENU and r["menu_options"] == ["schedule", "notifications"]
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"next_step_id": "notifications"})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "notifications"
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {
        "approvers": [dev_id], "answer_recipients": [], "title": "Chores?", "message": "{totals}", "summary": False})
    assert r["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(entry.entry_id).options["approvers"] == [dev_id]


async def _child_flow(hass, entry, slug, data):
    sub_id = next(s.subentry_id for s in entry.subentries.values() if s.data.get("slug") == slug)
    r = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "child"), context={"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": sub_id})
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], data)
    await hass.async_block_till_done()
    return r


async def test_rename_child_changes_ids_and_keeps_values(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await turn(hass, "switch.family_chores_faith_make_bed")
    r = await _child_flow(hass, entry, "faith", {"name": "Faithy", "number": 2, "change_ids": True})
    assert r["type"] is FlowResultType.ABORT
    ent = er.async_get(hass)
    assert ent.async_get("switch.family_chores_faith_make_bed") is None
    assert val(hass, "switch.family_chores_faithy_make_bed") == "on"
    assert hass.states.get("number.family_chores_faithy_bank")
    assert hass.states.get("number.family_chores_faithy_make_bed_weight")
    names = {d.name for d in dr.async_get(hass).devices}
    assert {"Faithy", "Faithy Chores"} <= names
    assert any(s.title == "Kid 2 Faithy" for s in entry.subentries.values())
    # A new chore for her gets the new ID
    await chore_flow(hass, entry, "kid_chores", "add", {"name": "Feed Dog", "weight": 1, "kids": ["faith"]})
    assert hass.states.get("switch.family_chores_faithy_feed_dog")


async def test_rename_child_without_changing_ids(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await _child_flow(hass, entry, "faith", {"name": "Faithy", "number": 2, "change_ids": False})
    assert hass.states.get("switch.family_chores_faith_make_bed")
    assert hass.states.get("switch.family_chores_faith_make_bed").name == "Faithy Chores Make Bed"


async def test_rename_child_refuses_taken_ids_and_numbers(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await _child_flow(hass, entry, "faith", {"name": "Trustin", "number": 2, "change_ids": True})
    assert r["errors"] == {"name": "ids_taken"}
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"name": "Faith", "number": 1,
                                                                            "change_ids": True})
    assert r["errors"] == {"number": "number_taken"}


async def test_add_child_number_default_and_title(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await hass.config_entries.subentries.async_init((entry.entry_id, "child"),
                                                        context={"source": config_entries.SOURCE_USER})
    default = next(f for f in r["data_schema"].schema if str(f) == "number").default()
    assert default == 3
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"name": "Hope", "number": 3,
                                                                            "rate_cents": 10, "start_bank": 0})
    assert r["title"] == "Kid 3 Hope"


async def test_edit_kid_chore_default_weight(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    # Faith has her own weight 4 for Make Bed
    await hass.services.async_call("number", "set_value", {"entity_id": "number.family_chores_faith_make_bed_weight",
                                                           "value": 4}, blocking=True)
    # Untick: only the default changes; Trustin (no own weight) keeps 1, Faith keeps 4
    await chore_flow(hass, entry, "kid_chores", "edit", {"chore": "make_bed"},
                     {"name": "Make Bed", "icon": "mdi:bed", "weight": 5, "apply_all": False, "kids": ["all"]})
    assert val(hass, "number.family_chores_trustin_make_bed_weight") == "1.0"
    assert val(hass, "number.family_chores_faith_make_bed_weight") == "4.0"
    # A kid added later gets the new default
    r = await hass.config_entries.subentries.async_init((entry.entry_id, "child"),
                                                        context={"source": config_entries.SOURCE_USER})
    await hass.config_entries.subentries.async_configure(r["flow_id"], {"name": "Hope", "number": 3,
                                                                        "rate_cents": 10, "start_bank": 0})
    await hass.async_block_till_done()
    assert val(hass, "number.family_chores_hope_make_bed_weight") == "5.0"
    # Ticked: everyone gets it
    await chore_flow(hass, entry, "kid_chores", "edit", {"chore": "make_bed"},
                     {"name": "Make Bed", "icon": "mdi:bed", "weight": 7, "apply_all": True, "kids": ["all"]})
    for kid in ("trustin", "faith", "hope"):
        assert val(hass, f"number.family_chores_{kid}_make_bed_weight") == "7.0", kid


async def test_edit_general_chore_weight(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    await chore_flow(hass, entry, "general_chores", "edit", {"chore": "kitchen"},
                     {"name": "Kitchen", "icon": "mdi:stove", "weight": 9})
    assert val(hass, "number.family_chores_general_kitchen_weight") == "9.0"
    assert hass.states.get("number.family_chores_general_kitchen_weight").name == "General Chores Kitchen weight"


async def test_tokens_ids_renamed_to_weight(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", subentries_data=base_subs())
    entry.add_to_hass(hass)
    ent = er.async_get(hass)
    trustin = next(s.subentry_id for s in entry.subentries.values() if s.data.get("slug") == "trustin")
    ent.async_get_or_create("number", DOMAIN, f"{entry.entry_id}_k:mow_lawn:trustin_weight", config_entry=entry,
                            config_subentry_id=trustin, suggested_object_id="family_chores_trustin_mow_lawn_tokens")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert ent.async_get("number.family_chores_trustin_mow_lawn_tokens") is None
    assert hass.states.get("number.family_chores_trustin_mow_lawn_weight")


# ── 0.1.5: settings menu, no phones, device API, minimum HA ────────────
def _settings_gear(hass, entry):
    return hass.config_entries.subentries.async_init(
        (entry.entry_id, "general_settings"),
        context={"source": config_entries.SOURCE_RECONFIGURE,
                 "subentry_id": fixed(entry, "general_settings").subentry_id})


SCHEDULE = {"approval_time": "19:00:00", "payout_time": "21:30:00", "require_approval": True,
            "only_notify_when_needed": False, "auto_payout": True, "reminder": True, "reminder_minutes": 20}


async def test_gear_schedule_changes_device_settings(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await _settings_gear(hass, entry)
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"next_step_id": "schedule"})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "schedule"
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], SCHEDULE)
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    # Same values as on the device page — nothing moved
    assert hass.states.get("time.family_chores_approval_time").state == "19:00:00"
    assert hass.states.get("time.family_chores_payout_time").state == "21:30:00"
    assert hass.states.get("switch.family_chores_only_notify_when_needed").state == "off"
    assert hass.states.get("switch.family_chores_require_approval").state == "on"
    assert float(hass.states.get("number.family_chores_reminder_minutes").state) == 20
    # And the device still changes the same setting
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.family_chores_only_notify_when_needed"},
                                   blocking=True)
    assert entry.runtime_data.setting("only_notify_when_needed") is True


async def test_configure_schedule_checks_times(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "schedule"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {**SCHEDULE, "approval_time": "22:00:00"})
    assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "approval_after_payout"}
    r = await hass.config_entries.options.async_configure(r["flow_id"], {**SCHEDULE, "approval_time": "19:45:00", "reminder_minutes": 120})
    assert r["errors"] == {"base": "reminder_out_of_range"}
    # Without approval the times don't have to line up
    r = await hass.config_entries.options.async_configure(r["flow_id"], {**SCHEDULE, "approval_time": "22:00:00",
                                                                         "require_approval": False})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    m = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
    assert m.setting("require_approval") is False and m.setting("approval_time") == "22:00:00"


async def test_notifications_without_phones(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    r = await _settings_gear(hass, entry)
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"next_step_id": "notifications"})
    assert "No phones yet" in r["description_placeholders"]["phones_note"]
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {
        "approvers": [], "answer_recipients": [], "title": "Chores?", "message": "{totals}", "summary": False})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful"


async def test_chores_device_connected_via_child(hass: HomeAssistant) -> None:
    entry = await setup(hass)
    reg = dr.async_get(hass)
    main = reg.async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_child_trustin"), entry.entry_id)
    chores = reg.async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_child_trustin_chores"), entry.entry_id)
    assert chores.via_device_id == main.id
    assert chores.config_subentry_id == main.config_subentry_id
    # Still linked after a reload
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    chores = reg.async_get(chores.id)
    assert chores.via_device_id == main.id


@pytest.mark.real_min_version
async def test_needs_ha_2026_11(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="HA Family Chores", data={})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    assert "2026.11.0" in entry.reason
