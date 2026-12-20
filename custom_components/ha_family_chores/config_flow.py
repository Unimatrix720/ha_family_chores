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
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .const import (
    ALL_KIDS,
    CONF_CHORES,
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
    SET_PAYOUT_TIME,
    SUB_CHILD,
    SUB_GENERAL,
    SUB_KID_CHORES,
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
    for kid, name in kids.items():
        rate = seed["rates"].get(kid, 0.10)
        subs.append(ConfigSubentryData(subentry_type=SUB_CHILD, title=name, unique_id=f"{SUB_CHILD}_{kid}",
                                       data={CONF_NAME: name, CONF_SLUG: kid,
                                             CONF_RATE_CENTS: round(rate * 100, 2), CONF_START_BANK: 0}))
    subs.append(ConfigSubentryData(subentry_type=SUB_GENERAL, title="General Chores", unique_id=SUB_GENERAL,
                                   data={CONF_CHORES: general}))
    kid_list = []
    for c in kid_chores.values():
        who = [ALL_KIDS] if set(c["kids"]) == set(kids) else c["kids"]
        kid_list.append({k: v for k, v in c.items() if k != "kids"} | {CONF_KIDS: who})
    subs.append(ConfigSubentryData(subentry_type=SUB_KID_CHORES, title="Kid Chores", unique_id=SUB_KID_CHORES,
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
        return {SUB_CHILD: ChildFlow, SUB_GENERAL: GeneralChoresFlow, SUB_KID_CHORES: KidChoresFlow}


# ── Configure → notifications ───────────────────────────────────────────
PHONES = selector.DeviceSelector(selector.DeviceSelectorConfig(integration="mobile_app", multiple=True))


class NotificationsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o = self.config_entry.options
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Optional(OPT_APPROVERS, default=o.get(OPT_APPROVERS, [])): PHONES,
            vol.Optional(OPT_ANSWER_RECIPIENTS, default=o.get(OPT_ANSWER_RECIPIENTS, [])): PHONES,
            vol.Required(OPT_TITLE, default=o.get(OPT_TITLE, DEFAULT_TITLE)): str,
            vol.Required(OPT_MESSAGE, default=o.get(OPT_MESSAGE, DEFAULT_MESSAGE)): str,
            vol.Required(OPT_SUMMARY, default=o.get(OPT_SUMMARY, False)): bool,
        }), description_placeholders={"totals": "{totals}"})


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


class ChildFlow(_Base):
    kind = SUB_CHILD

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            slug = slugify(name)
            if not slug or slug in RESERVED:
                errors[CONF_NAME] = "bad_name"
            elif self._taken(slug):
                errors[CONF_NAME] = "already_exists"
            else:
                return self.async_create_entry(title=name, unique_id=f"{SUB_CHILD}_{slug}", data={
                    CONF_NAME: name, CONF_SLUG: slug, CONF_RATE_CENTS: float(user_input[CONF_RATE_CENTS]),
                    CONF_START_BANK: float(user_input.get(CONF_START_BANK, 0))})
        return self.async_show_form(step_id="user", errors=errors, data_schema=vol.Schema({
            vol.Required(CONF_NAME): NAME_SEL,
            vol.Required(CONF_RATE_CENTS, default=10): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=1000, step=0.5, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="¢")),
            vol.Required(CONF_START_BANK, default=0): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=100000, step=0.01, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="$")),
        }))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        if user_input is not None:
            name = user_input[CONF_NAME].strip() or sub.data[CONF_NAME]
            return self.async_update_and_abort(self._get_entry(), sub, title=name,
                                               data={**sub.data, CONF_NAME: name})
        return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema({
            vol.Required(CONF_NAME, default=sub.data[CONF_NAME]): NAME_SEL}))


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
        return self.async_create_entry(title=self.title_text, unique_id=self.kind, data={CONF_CHORES: []})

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
                return self._save(chores)
        schema = {vol.Required(CONF_NAME, default=chore[CONF_NAME]): NAME_SEL,
                  vol.Optional(CONF_ICON, default=chore.get(CONF_ICON, DEFAULT_ICON)): ICON_SEL}
        if self.with_kids:
            schema[vol.Required(CONF_KIDS, default=list(chore.get(CONF_KIDS) or [ALL_KIDS]))] = self._kids_selector()
        return self.async_show_form(step_id="edit_chore", errors=errors, data_schema=vol.Schema(schema),
                                    description_placeholders={"chore": chore[CONF_NAME]})

    async def async_step_remove(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return self._save([c for c in self._chores() if c[CONF_SLUG] != user_input["chore"]])
        return self.async_show_form(step_id="remove", data_schema=vol.Schema({vol.Required("chore"): self._pick()}))


class GeneralChoresFlow(_ChoreListFlow):
    kind = SUB_GENERAL
    title_text = "General Chores"


class KidChoresFlow(_ChoreListFlow):
    kind = SUB_KID_CHORES
    title_text = "Kid Chores"
    with_kids = True
