"""Setup, notifications (Configure), and the Add child / chore flows."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .manager import parse_time, time_problem

from .const import (
    ALL_KIDS,
    CONF_APPLY_ALL,
    CONF_CHANGE_IDS,
    CONF_CHORES,
    CONF_ID_PART,
    CONF_NUMBER,
    CONF_ICON,
    CONF_KIDS,
    CONF_NAME,
    CONF_RATE_CENTS,
    CONF_SLUG,
    CONF_START_BANK,
    CONF_WEIGHT,
    DEFAULT_ICON,
    DEFAULT_MESSAGE,
    DEFAULT_TITLE,
    DOMAIN,
    NAME,
    OPT_ANSWER_RECIPIENTS,
    OPT_APPROVERS,
    OPT_MESSAGE,
    OPT_SUMMARY,
    OPT_TITLE,
    SET_APPROVAL_TIME,
    SET_AUTO_PAYOUT,
    SET_ONLY_WHEN_NEEDED,
    SET_PAYOUT_TIME,
    SET_REMINDER,
    SET_REMINDER_MINUTES,
    SET_REQUIRE_APPROVAL,
    SUB_CHILD,
    SUB_GENERAL,
    SUB_KID_CHORES,
    SUB_SETTINGS,
    TITLES,
    child_title,
)

RESERVED = {"general", "pay", "payout", "approval", "approved", "reminder", "require", "only", "auto",
            "send", "reset", "status", "last"}


# ── Finding the old chores_* helpers ────────────────────────────────────
def find_old_setup(hass: HomeAssistant) -> dict[str, Any] | None:
    """Read the chores installer's helpers into subentries and starting values."""
    states = {s.entity_id: s for s in hass.states.async_all()}
    kids: dict[str, str] = {}
    for eid, st in states.items():
        m = re.fullmatch(r"input_number\.chores_([a-z0-9_]+)_bank", eid)
        if m:
            slug = m.group(1)
            label = lr.async_get(hass).async_get_label(f"chores_{slug}")
            name = label.name.removeprefix("Chores ").strip() if label else \
                str(st.attributes.get("friendly_name", slug)).removesuffix(" Bank").strip()
            kids[slug] = name or slug.title()
    if not kids:
        return None

    def num(eid: str) -> float | None:
        st = states.get(eid)
        try:
            return float(st.state) if st else None
        except ValueError:
            return None

    weights: dict[str, float] = {}
    general = []
    for eid, st in sorted(states.items()):
        m = re.fullmatch(r"input_boolean\.chores_general_([a-z0-9_]+)", eid)
        if m:
            slug = m.group(1)
            w = num(f"input_number.chores_general_{slug}_weight")
            general.append({CONF_NAME: str(st.attributes.get("friendly_name", slug)), CONF_SLUG: slug,
                            CONF_ICON: st.attributes.get("icon") or DEFAULT_ICON, CONF_WEIGHT: w if w is not None else 1})
            if w is not None:
                weights[f"g:{slug}"] = w

    kid_chores: dict[str, dict[str, Any]] = {}
    for kid, kname in kids.items():
        for eid, st in sorted(states.items()):
            m = re.fullmatch(rf"input_boolean\.chores_{kid}_([a-z0-9_]+)", eid)
            if not m or m.group(1).startswith(tuple(f"{k}_" for k in kids if k != kid and k.startswith(f"{kid}_"))):
                continue
            slug = m.group(1)
            name = str(st.attributes.get("friendly_name", slug))
            name = name[len(kname):].strip() if name.lower().startswith(kname.lower() + " ") else name
            c = kid_chores.setdefault(slug, {CONF_NAME: name, CONF_SLUG: slug,
                                             CONF_ICON: st.attributes.get("icon") or DEFAULT_ICON,
                                             CONF_WEIGHT: 1, "kids": []})
            c["kids"].append(kid)
            w = num(f"input_number.chores_{kid}_{slug}_weight")
            if w is not None:
                weights[f"k:{slug}:{kid}"] = w
                c[CONF_WEIGHT] = w if len(c["kids"]) == 1 else c[CONF_WEIGHT]

    seed: dict[str, Any] = {"weights": weights, "rates": {}, "bank": {}, "tokens": {}, "extra": {}}
    for kid in kids:
        for key, suffix in (("rates", "rate"), ("bank", "bank"), ("tokens", "tokens"), ("extra", "extra")):
            v = num(f"input_number.chores_{kid}_{suffix}")
            if v is not None:
                seed[key][kid] = v
    for key, eid in ((SET_PAYOUT_TIME, "input_datetime.chores_payout_time"),
                     (SET_APPROVAL_TIME, "input_datetime.chores_approval_time")):
        st = states.get(eid)
        if st and re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", st.state):
            seed[key] = st.state

    subs: list[ConfigSubentryData] = []
    for n, (kid, name) in enumerate(kids.items(), 1):
        rate = seed["rates"].get(kid, 0.10)
        subs.append(ConfigSubentryData(subentry_type=SUB_CHILD, title=child_title(n, name),
                                       unique_id=f"{SUB_CHILD}_{kid}",
                                       data={CONF_NAME: name, CONF_SLUG: kid, CONF_ID_PART: kid, CONF_NUMBER: n,
                                             CONF_RATE_CENTS: round(rate * 100, 2), CONF_START_BANK: 0}))
    subs.append(ConfigSubentryData(subentry_type=SUB_SETTINGS, title=TITLES[SUB_SETTINGS], unique_id=SUB_SETTINGS,
                                   data={}))
    subs.append(ConfigSubentryData(subentry_type=SUB_GENERAL, title=TITLES[SUB_GENERAL], unique_id=SUB_GENERAL,
                                   data={CONF_CHORES: general}))
    kid_list = []
    for c in kid_chores.values():
        who = [ALL_KIDS] if set(c["kids"]) == set(kids) else c["kids"]
        kid_list.append({k: v for k, v in c.items() if k != "kids"} | {CONF_KIDS: who})
    subs.append(ConfigSubentryData(subentry_type=SUB_KID_CHORES, title=TITLES[SUB_KID_CHORES], unique_id=SUB_KID_CHORES,
                                   data={CONF_CHORES: kid_list}))
    return {"subentries": subs, "seed": seed, "kids": kids, "general": len(general), "kid_chores": len(kid_chores),
            "bank": sum(seed["bank"].values())}


# ── Main flow ───────────────────────────────────────────────────────────
class FamilyChoresConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._old: dict[str, Any] | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        self._old = find_old_setup(self.hass)
        if not self._old:
            return self.async_create_entry(title=NAME, data={})
        return await self.async_step_import_old()

    async def async_step_import_old(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._old is not None
        if user_input is not None:
            if user_input["import_old"]:
                return self.async_create_entry(title=NAME, data={"import": self._old["seed"]},
                                               subentries=self._old["subentries"])
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(
            step_id="import_old",
            data_schema=vol.Schema({vol.Required("import_old", default=True): bool}),
            description_placeholders={
                "kids": ", ".join(self._old["kids"].values()),
                "general": str(self._old["general"]),
                "kid_chores": str(self._old["kid_chores"]),
                "bank": f"{self._old['bank']:.2f}",
            })

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return NotificationsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUB_SETTINGS: SettingsFlow, SUB_GENERAL: GeneralChoresFlow, SUB_KID_CHORES: KidChoresFlow,
                SUB_CHILD: ChildFlow}


# ── The gear: a menu with Schedule & approval and Notifications ─────────
PHONES = selector.DeviceSelector(selector.DeviceSelectorConfig(integration="mobile_app", multiple=True))
NO_PHONES = ("\n\n**No phones yet.** Install the Home Assistant Companion app on a phone and sign in to this "
             "Home Assistant, then come back here to pick it. You can save this form without phones; turn off "
             "Require approval under Schedule & approval if this home won't use phones.")
SCHEDULE_FIELDS = (SET_REQUIRE_APPROVAL, SET_ONLY_WHEN_NEEDED, SET_AUTO_PAYOUT, SET_REMINDER)


def notifications_schema(o: dict[str, Any]) -> vol.Schema:
    return vol.Schema({
        vol.Optional(OPT_APPROVERS, default=o.get(OPT_APPROVERS, [])): PHONES,
        vol.Optional(OPT_ANSWER_RECIPIENTS, default=o.get(OPT_ANSWER_RECIPIENTS, [])): PHONES,
        vol.Required(OPT_TITLE, default=o.get(OPT_TITLE, DEFAULT_TITLE)): str,
        vol.Required(OPT_MESSAGE, default=o.get(OPT_MESSAGE, DEFAULT_MESSAGE)): str,
        vol.Required(OPT_SUMMARY, default=o.get(OPT_SUMMARY, False)): bool,
    })


def schedule_schema(m: Any) -> vol.Schema:
    return vol.Schema({
        vol.Required(SET_APPROVAL_TIME, default=m.setting(SET_APPROVAL_TIME)): selector.TimeSelector(),
        vol.Required(SET_PAYOUT_TIME, default=m.setting(SET_PAYOUT_TIME)): selector.TimeSelector(),
        **{vol.Required(k, default=bool(m.setting(k))): bool for k in SCHEDULE_FIELDS},
        vol.Required(SET_REMINDER_MINUTES, default=int(m.setting(SET_REMINDER_MINUTES))): selector.NumberSelector(
            selector.NumberSelectorConfig(min=5, max=120, step=1, mode=selector.NumberSelectorMode.BOX,
                                          unit_of_measurement="min")),
    })


class _GearMenu:
    """Shared by the main Configure gear and the ⚙ on 1. General Settings.

    Schedule & approval edits the same values as the switches and times on the device page.
    """

    _menu_step = ""

    def _entry(self) -> ConfigEntry:
        raise NotImplementedError

    def _done(self, options: dict[str, Any] | None) -> Any:
        raise NotImplementedError

    def _menu(self) -> Any:
        return self.async_show_menu(step_id=self._menu_step, menu_options=["schedule", "notifications"])

    async def async_step_schedule(self, user_input: dict[str, Any] | None = None) -> Any:
        m = getattr(self._entry(), "runtime_data", None)
        if m is None:
            return self.async_abort(reason="not_loaded")
        errors: dict[str, str] = {}
        if user_input is not None:
            minutes = int(user_input[SET_REMINDER_MINUTES])
            problem = time_problem(user_input[SET_APPROVAL_TIME], user_input[SET_PAYOUT_TIME], minutes,
                                   user_input[SET_REQUIRE_APPROVAL], user_input[SET_REMINDER])
            if problem:
                errors["base"] = problem
            else:
                for key in (SET_APPROVAL_TIME, SET_PAYOUT_TIME):
                    value = parse_time(user_input[key]).strftime("%H:%M:%S")
                    if m.setting(key) != value:
                        m.set_setting(key, value)
                for key in SCHEDULE_FIELDS:
                    if bool(m.setting(key)) != user_input[key]:
                        m.set_setting(key, user_input[key])
                if int(m.setting(SET_REMINDER_MINUTES)) != minutes:
                    m.set_setting(SET_REMINDER_MINUTES, minutes)
                return self._done(None)
            return self.async_show_form(step_id="schedule", errors=errors,
                                        data_schema=self.add_suggested_values_to_schema(schedule_schema(m), user_input))
        return self.async_show_form(step_id="schedule", data_schema=schedule_schema(m))

    async def async_step_notifications(self, user_input: dict[str, Any] | None = None) -> Any:
        entry = self._entry()
        if user_input is not None:
            return self._done({**entry.options, **user_input})
        has_phones = bool(self.hass.config_entries.async_entries("mobile_app"))
        return self.async_show_form(step_id="notifications", data_schema=notifications_schema(dict(entry.options)),
                                    description_placeholders={"totals": "{totals}",
                                                              "phones_note": "" if has_phones else NO_PHONES})


class NotificationsFlow(_GearMenu, OptionsFlow):
    """The main Configure gear."""

    _menu_step = "init"

    def _entry(self) -> ConfigEntry:
        return self.config_entry

    def _done(self, options: dict[str, Any] | None) -> ConfigFlowResult:
        return self.async_create_entry(data=dict(self.config_entry.options) if options is None else options)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self._menu()


# ── Subentry flows ──────────────────────────────────────────────────────
NAME_SEL = selector.TextSelector()
ICON_SEL = selector.IconSelector()
WEIGHT_SEL = selector.NumberSelector(selector.NumberSelectorConfig(min=0, max=1000, step=1,
                                                                   mode=selector.NumberSelectorMode.BOX))


class _Base(ConfigSubentryFlow):
    kind = ""

    def _taken(self, slug: str, ignore: str | None = None) -> bool:
        entry = self._get_entry()
        return any(s.subentry_type == self.kind and s.data.get(CONF_SLUG) == slug and s.subentry_id != ignore
                   for s in entry.subentries.values())

    def _children(self) -> list[selector.SelectOptionDict]:
        entry = self._get_entry()
        return [selector.SelectOptionDict(value=s.data[CONF_SLUG], label=s.data[CONF_NAME])
                for s in entry.subentries.values() if s.subentry_type == SUB_CHILD]


class SettingsFlow(_GearMenu, _Base):
    """The fixed "1. General Settings" entry: its gear opens the same menu as Configure."""

    kind = SUB_SETTINGS
    _menu_step = "reconfigure"

    def _entry(self) -> ConfigEntry:
        return self._get_entry()

    def _done(self, options: dict[str, Any] | None) -> SubentryFlowResult:
        if options is not None:
            self.hass.config_entries.async_update_entry(self._get_entry(), options=options)
        return self.async_abort(reason="reconfigure_successful")

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if any(s.subentry_type == self.kind for s in self._get_entry().subentries.values()):
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(title=TITLES[SUB_SETTINGS], unique_id=SUB_SETTINGS, data={})

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._menu()


KID_NUMBER = selector.NumberSelector(selector.NumberSelectorConfig(min=1, max=9, step=1,
                                                                   mode=selector.NumberSelectorMode.BOX))


class ChildFlow(_Base):
    kind = SUB_CHILD

    def _numbers(self, ignore: str | None = None) -> set[int]:
        return {int(s.data.get(CONF_NUMBER) or 0) for s in self._get_entry().subentries.values()
                if s.subentry_type == SUB_CHILD and s.subentry_id != ignore}

    def _id_parts(self, ignore: str | None = None) -> set[str]:
        return {s.data.get(CONF_ID_PART) or s.data[CONF_SLUG] for s in self._get_entry().subentries.values()
                if s.subentry_type == SUB_CHILD and s.subentry_id != ignore}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        taken = self._numbers()
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            slug = slugify(name)
            number = int(user_input[CONF_NUMBER])
            if not slug or slug in RESERVED:
                errors[CONF_NAME] = "bad_name"
            elif self._taken(slug) or slug in self._id_parts():
                errors[CONF_NAME] = "already_exists"
            elif number in taken:
                errors[CONF_NUMBER] = "number_taken"
            else:
                return self.async_create_entry(title=child_title(number, name), unique_id=f"{SUB_CHILD}_{slug}", data={
                    CONF_NAME: name, CONF_SLUG: slug, CONF_ID_PART: slug, CONF_NUMBER: number,
                    CONF_RATE_CENTS: float(user_input[CONF_RATE_CENTS]),
                    CONF_START_BANK: float(user_input.get(CONF_START_BANK, 0))})
        next_free = next((i for i in range(1, 10) if i not in taken), 9)
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_NAME): NAME_SEL,
            vol.Required(CONF_NUMBER, default=next_free): KID_NUMBER,
            vol.Required(CONF_RATE_CENTS, default=10): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=1000, step=0.5, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="¢")),
            vol.Required(CONF_START_BANK, default=0): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=100000, step=0.01, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="$")),
        }))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        entry = self._get_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip() or sub.data[CONF_NAME]
            number = int(user_input[CONF_NUMBER])
            old_part = sub.data.get(CONF_ID_PART) or sub.data[CONF_SLUG]
            new_part = slugify(name) if user_input.get(CONF_CHANGE_IDS) else old_part
            renames: dict[str, str] = {}
            if number in self._numbers(ignore=sub.subentry_id):
                errors[CONF_NUMBER] = "number_taken"
            elif not new_part or new_part in RESERVED:
                errors[CONF_NAME] = "bad_name"
            elif new_part != old_part:
                renames = self._planned_renames(entry, sub.subentry_id, old_part, new_part)
                if new_part in self._id_parts(ignore=sub.subentry_id) or renames is None:
                    errors[CONF_NAME] = "ids_taken"
            if not errors:
                ent_reg = er.async_get(self.hass)
                for old, new in (renames or {}).items():
                    ent_reg.async_update_entity(old, new_entity_id=new)
                return self.async_update_and_abort(entry, sub, title=child_title(number, name), data={
                    **sub.data, CONF_NAME: name, CONF_NUMBER: number, CONF_ID_PART: new_part})
        return self.async_show_form(step_id="reconfigure", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_NAME, default=sub.data[CONF_NAME]): NAME_SEL,
            vol.Required(CONF_NUMBER, default=int(sub.data.get(CONF_NUMBER) or 1)): KID_NUMBER,
            vol.Required(CONF_CHANGE_IDS, default=True): bool,
        }))

    def _planned_renames(self, entry: ConfigEntry, sub_id: str, old_part: str,
                         new_part: str) -> dict[str, str] | None:
        """Entity ID moves for this child's entities, or None if any new ID is already taken."""
        ent_reg = er.async_get(self.hass)
        old_prefix, new_prefix = f"family_chores_{old_part}_", f"family_chores_{new_part}_"
        moves: dict[str, str] = {}
        for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
            if ent.config_subentry_id != sub_id:
                continue
            domain, obj = ent.entity_id.split(".", 1)
            if obj.startswith(old_prefix):
                moves[ent.entity_id] = f"{domain}.{new_prefix}{obj[len(old_prefix):]}"
        for new in moves.values():
            if ent_reg.async_get(new) or self.hass.states.get(new):
                return None
        return moves


class _ChoreListFlow(_Base):
    """The fixed General Chores / Kid Chores entry: its gear opens Add / Edit / Remove."""

    with_kids = False

    def __init__(self) -> None:
        super().__init__()
        self._editing: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        # The entry is made automatically; the "+ Add" button only lands here if it already exists.
        if any(s.subentry_type == self.kind for s in self._get_entry().subentries.values()):
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(title=TITLES[self.kind], unique_id=self.kind, data={CONF_CHORES: []})

    def _chores(self) -> list[dict[str, Any]]:
        return [dict(c) for c in self._get_reconfigure_subentry().data.get(CONF_CHORES, [])]

    def _save(self, chores: list[dict[str, Any]]) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        return self.async_update_and_abort(self._get_entry(), sub, data={**sub.data, CONF_CHORES: chores})

    def _pick(self) -> selector.SelectSelector:
        return selector.SelectSelector(selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value=c[CONF_SLUG], label=c[CONF_NAME]) for c in self._chores()],
            mode=selector.SelectSelectorMode.DROPDOWN))

    def _kids_selector(self) -> selector.SelectSelector:
        return selector.SelectSelector(selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value=ALL_KIDS, label="All kids (and kids added later)")]
            + self._children(), multiple=True, mode=selector.SelectSelectorMode.LIST))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        options = ["add", "edit", "remove"] if self._chores() else ["add"]
        return self.async_show_menu(step_id="reconfigure", menu_options=options)

    async def async_step_add(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            slug = slugify(name)
            chores = self._chores()
            kids = list(user_input.get(CONF_KIDS) or [])
            if not slug:
                errors[CONF_NAME] = "bad_name"
            elif any(c[CONF_SLUG] == slug for c in chores):
                errors[CONF_NAME] = "already_exists"
            elif self.with_kids and not kids:
                errors[CONF_KIDS] = "no_kids"
            else:
                chore = {CONF_NAME: name, CONF_SLUG: slug, CONF_ICON: user_input.get(CONF_ICON) or DEFAULT_ICON,
                         CONF_WEIGHT: float(user_input[CONF_WEIGHT])}
                if self.with_kids:
                    chore[CONF_KIDS] = [ALL_KIDS] if ALL_KIDS in kids else kids
                return self._save(chores + [chore])
        schema = {vol.Required(CONF_NAME): NAME_SEL,
                  vol.Optional(CONF_ICON, default=DEFAULT_ICON): ICON_SEL,
                  vol.Required(CONF_WEIGHT, default=1): WEIGHT_SEL}
        if self.with_kids:
            schema[vol.Required(CONF_KIDS, default=[ALL_KIDS])] = self._kids_selector()
        return self.async_show_form(step_id="add", errors=errors, data_schema=vol.Schema(schema))

    async def async_step_edit(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            self._editing = user_input["chore"]
            return await self.async_step_edit_chore()
        return self.async_show_form(step_id="edit", data_schema=vol.Schema({vol.Required("chore"): self._pick()}))

    async def async_step_edit_chore(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        chores = self._chores()
        chore = next(c for c in chores if c[CONF_SLUG] == self._editing)
        errors: dict[str, str] = {}
        if user_input is not None:
            kids = list(user_input.get(CONF_KIDS) or [])
            if self.with_kids and not kids:
                errors[CONF_KIDS] = "no_kids"
            else:
                chore[CONF_NAME] = user_input[CONF_NAME].strip() or chore[CONF_NAME]
                chore[CONF_ICON] = user_input.get(CONF_ICON) or DEFAULT_ICON
                if self.with_kids:
                    chore[CONF_KIDS] = [ALL_KIDS] if ALL_KIDS in kids else kids
                if CONF_WEIGHT in user_input:
                    self._set_weights(chore, float(user_input[CONF_WEIGHT]), user_input.get(CONF_APPLY_ALL, True))
                return self._save(chores)
        schema = {vol.Required(CONF_NAME, default=chore[CONF_NAME]): NAME_SEL,
                  vol.Optional(CONF_ICON, default=chore.get(CONF_ICON, DEFAULT_ICON)): ICON_SEL,
                  vol.Required(CONF_WEIGHT, default=self._current_weight(chore)): WEIGHT_SEL}
        if self.with_kids:
            schema[vol.Required(CONF_APPLY_ALL, default=True)] = bool
            schema[vol.Required(CONF_KIDS, default=list(chore.get(CONF_KIDS) or [ALL_KIDS]))] = self._kids_selector()
        return self.async_show_form(step_id="edit_chore", errors=errors, data_schema=vol.Schema(schema),
                                    description_placeholders={"chore": chore[CONF_NAME]})

    def _manager(self):
        return getattr(self._get_entry(), "runtime_data", None)

    def _current_weight(self, chore: dict[str, Any]) -> float:
        """General chores: the live weight (it may have been changed on the device). Kid chores: the default."""
        m = self._manager()
        if not self.with_kids and m is not None:
            return m.weight(f"g:{chore[CONF_SLUG]}")
        return float(chore.get(CONF_WEIGHT, 1))

    def _set_weights(self, chore: dict[str, Any], weight: float, apply_all: bool) -> None:
        """Save the new weight. Kid chores: the default, plus every kid's weight when apply_all is ticked;
        unticked keeps each kid's current weight by pinning it before the default changes."""
        m = self._manager()
        slug = chore[CONF_SLUG]
        if m is None:
            chore[CONF_WEIGHT] = weight
            return
        if not self.with_kids:
            chore[CONF_WEIGHT] = weight
            m.data["weights"][f"g:{slug}"] = weight
        else:
            kids = list(m.children) if ALL_KIDS in (chore.get(CONF_KIDS) or [ALL_KIDS]) else chore[CONF_KIDS]
            for kid in kids:
                key = f"k:{slug}:{kid}"
                if apply_all:
                    m.data["weights"][key] = weight
                elif key not in m.data["weights"]:
                    m.data["weights"][key] = float(chore.get(CONF_WEIGHT, 1))
            chore[CONF_WEIGHT] = weight
        m.save()

    async def async_step_remove(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return self._save([c for c in self._chores() if c[CONF_SLUG] != user_input["chore"]])
        return self.async_show_form(step_id="remove", data_schema=vol.Schema({vol.Required("chore"): self._pick()}))


class GeneralChoresFlow(_ChoreListFlow):
    kind = SUB_GENERAL


class KidChoresFlow(_ChoreListFlow):
    kind = SUB_KID_CHORES
    with_kids = True
