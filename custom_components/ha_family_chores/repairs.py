"""Fix buttons for the Repairs: pick approver phones, turn off old automations, fix the times."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import data_entry_flow
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import selector

from .const import (
    DOMAIN,
    OPT_ANSWER_RECIPIENTS,
    OPT_APPROVERS,
    SET_APPROVAL_TIME,
    SET_PAYOUT_TIME,
    SET_REMINDER,
    SET_REMINDER_MINUTES,
    SET_REQUIRE_APPROVAL,
)
from .manager import ChoresManager, parse_time, time_problem

PHONES = selector.DeviceSelector(selector.DeviceSelectorConfig(integration="mobile_app", multiple=True))


def _manager(hass: HomeAssistant, data: dict[str, Any] | None) -> ChoresManager | None:
    entry = hass.config_entries.async_get_entry((data or {}).get("entry_id", ""))
    return getattr(entry, "runtime_data", None) if entry and entry.domain == DOMAIN else None


class NoApproversFix(RepairsFlow):
    def __init__(self, data: dict[str, Any] | None) -> None:
        self.data = data

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> data_entry_flow.FlowResult:
        # The repairs manager passes the issue's data here, not a user's answer
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> data_entry_flow.FlowResult:
        m = _manager(self.hass, self.data)
        if m is None:
            return self.async_abort(reason="not_loaded")
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("no_approval"):
                m.set_setting(SET_REQUIRE_APPROVAL, False)
                return self.async_create_entry(data={})
            if not user_input.get(OPT_APPROVERS):
                errors["base"] = "pick_phones"
            else:
                self.hass.config_entries.async_update_entry(m.entry, options={
                    **m.entry.options, OPT_APPROVERS: user_input[OPT_APPROVERS],
                    OPT_ANSWER_RECIPIENTS: user_input.get(OPT_ANSWER_RECIPIENTS, [])})
                return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm", errors=errors, data_schema=vol.Schema({
            vol.Optional(OPT_APPROVERS, default=[]): PHONES,
            vol.Optional(OPT_ANSWER_RECIPIENTS, default=[]): PHONES,
            vol.Required("no_approval", default=False): bool,
        }), description_placeholders={"phones_note": "" if self.hass.config_entries.async_entries("mobile_app") else (
            "\n\n**No phones yet.** Install the Home Assistant Companion app on a phone and sign in to this "
            "Home Assistant, then come back. Or tick the box below.")})


class OldAutomationsFix(RepairsFlow):
    def __init__(self, data: dict[str, Any] | None) -> None:
        self.data = data

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> data_entry_flow.FlowResult:
        # The repairs manager passes the issue's data here, not a user's answer
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> data_entry_flow.FlowResult:
        entities = list((self.data or {}).get("entities") or [])
        if user_input is not None:
            if entities:
                await self.hass.services.async_call("automation", "turn_off", {"entity_id": entities}, blocking=True)
            return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm", data_schema=vol.Schema({}),
                                    description_placeholders={"entities": ", ".join(entities) or "none"})


class TimesFix(RepairsFlow):
    def __init__(self, data: dict[str, Any] | None) -> None:
        self.data = data

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> data_entry_flow.FlowResult:
        # The repairs manager passes the issue's data here, not a user's answer
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> data_entry_flow.FlowResult:
        m = _manager(self.hass, self.data)
        if m is None:
            return self.async_abort(reason="not_loaded")
        errors: dict[str, str] = {}
        if user_input is not None:
            a = parse_time(user_input[SET_APPROVAL_TIME])
            p = parse_time(user_input[SET_PAYOUT_TIME])
            minutes = int(user_input[SET_REMINDER_MINUTES])
            problem = time_problem(user_input[SET_APPROVAL_TIME], user_input[SET_PAYOUT_TIME], minutes,
                                   bool(m.setting(SET_REQUIRE_APPROVAL)), bool(m.setting(SET_REMINDER)))
            if problem:
                errors["base"] = problem
            else:
                m.set_setting(SET_APPROVAL_TIME, a.strftime("%H:%M:%S"))
                m.set_setting(SET_PAYOUT_TIME, p.strftime("%H:%M:%S"))
                m.set_setting(SET_REMINDER_MINUTES, minutes)
                return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm", errors=errors, data_schema=vol.Schema({
            vol.Required(SET_APPROVAL_TIME, default=m.setting(SET_APPROVAL_TIME)): selector.TimeSelector(),
            vol.Required(SET_PAYOUT_TIME, default=m.setting(SET_PAYOUT_TIME)): selector.TimeSelector(),
            vol.Required(SET_REMINDER_MINUTES, default=int(m.setting(SET_REMINDER_MINUTES))): selector.NumberSelector(
                selector.NumberSelectorConfig(min=5, max=120, step=1, mode=selector.NumberSelectorMode.BOX,
                                              unit_of_measurement="min")),
        }))


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str,
                                data: dict[str, Any] | None) -> RepairsFlow:
    if issue_id.startswith("no_approvers_"):
        return NoApproversFix(data)
    if issue_id.startswith("old_automations_"):
        return OldAutomationsFix(data)
    return TimesFix(data)
