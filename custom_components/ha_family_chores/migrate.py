"""Keep the subentries in the current layout.

0.1.4: a fixed "1. General Settings" entry holds the settings device; the fixed entries
are numbered so they sort first; children are titled "Kid <n> <name>".


0.1.0 made one subentry per chore. HA lists a device under only one subentry, so the
child and General Chores devices jumped between chores. From 0.1.1 there is one fixed
General Chores entry and one fixed Kid Chores entry; each child's chore entities
belong to that child's entry.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_CHORES,
    CONF_ID_PART,
    CONF_NAME,
    CONF_NUMBER,
    CONF_SLUG,
    DOMAIN,
    SUB_SETTINGS,
    TITLES,
    child_title,
    OLD_SUB_GENERAL,
    OLD_SUB_KID_CHORE,
    SUB_CHILD,
    SUB_GENERAL,
    SUB_KID_CHORES,
)

_LOGGER = logging.getLogger(__name__)

@callback
def async_prepare_subentries(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Create the fixed General/Kid Chores entries and fold 0.1.0 chore entries into them."""
    subs = list(entry.subentries.values())
    old_general = [s for s in subs if s.subentry_type == OLD_SUB_GENERAL]
    old_kid = [s for s in subs if s.subentry_type == OLD_SUB_KID_CHORE]

    fixed: dict[str, ConfigSubentry] = {}
    for kind, olds in ((SUB_GENERAL, old_general), (SUB_KID_CHORES, old_kid)):
        current = next((s for s in subs if s.subentry_type == kind), None)
        chores = list(current.data.get(CONF_CHORES, [])) if current else []
        have = {c[CONF_SLUG] for c in chores}
        for old in olds:
            if old.data.get(CONF_SLUG) not in have:
                chores.append(dict(old.data))
                have.add(old.data[CONF_SLUG])
        if current is None:
            current = ConfigSubentry(data={CONF_CHORES: chores}, subentry_type=kind, title=TITLES[kind],
                                     unique_id=kind)
            hass.config_entries.async_add_subentry(entry, current)
        elif olds:
            hass.config_entries.async_update_subentry(entry, current, data={**current.data, CONF_CHORES: chores})
        fixed[kind] = current

    if old_general or old_kid:
        _fold_old_chores(hass, entry, subs, old_general, old_kid, fixed)
    _settings_entry(hass, entry)
    _titles_and_numbers(hass, entry)


def _fold_old_chores(hass, entry, subs, old_general, old_kid, fixed) -> None:

    # Move the old entities and devices onto their new entries before the old ones go,
    # so nothing is deleted (entity IDs, names and history stay).
    children = {s.data[CONF_SLUG]: s.subentry_id for s in subs if s.subentry_type == SUB_CHILD}
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    old_ids = {s.subentry_id for s in old_general + old_kid}
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if ent.config_subentry_id not in old_ids:
            continue
        key = ent.unique_id.removeprefix(f"{entry.entry_id}_")
        target = None
        if key.startswith("g:"):
            target = fixed[SUB_GENERAL].subentry_id
        elif key.startswith("k:"):
            target = children.get(key.split(":")[2].rsplit("_", 1)[0])
        if target:
            ent_reg.async_update_entity(ent.entity_id, config_subentry_id=target)
    general_dev = dev_reg.async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}_general")})
    if general_dev:
        dev_reg.async_update_device(general_dev.id, add_config_entry_id=entry.entry_id,
                                    add_config_subentry_id=fixed[SUB_GENERAL].subentry_id)
    for old in old_general + old_kid:
        hass.config_entries.async_remove_subentry(entry, old.subentry_id)
    _LOGGER.info("Moved %d general and %d kid chores into the General Chores / Kid Chores entries",
                 len(old_general), len(old_kid))



@callback
def _settings_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """0.1.4: the settings device and its entities move from the main entry into "1. General Settings"."""
    sub = next((s for s in entry.subentries.values() if s.subentry_type == SUB_SETTINGS), None)
    if sub is None:
        sub = ConfigSubentry(data={}, subentry_type=SUB_SETTINGS, title=TITLES[SUB_SETTINGS], unique_id=SUB_SETTINGS)
        hass.config_entries.async_add_subentry(entry, sub)
    ent_reg = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if ent.config_subentry_id is None:
            ent_reg.async_update_entity(ent.entity_id, config_subentry_id=sub.subentry_id)
    dev_reg = dr.async_get(hass)
    dev = dev_reg.async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}_settings")})
    if dev and None in dev.config_entries_subentries.get(entry.entry_id, set()):
        dev_reg.async_update_device(dev.id, add_config_entry_id=entry.entry_id,
                                    add_config_subentry_id=sub.subentry_id)
        dev_reg.async_update_device(dev.id, remove_config_entry_id=entry.entry_id, remove_config_subentry_id=None)


@callback
def _titles_and_numbers(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Numbered titles for the fixed entries; Kid <n> titles (and numbers) for the children."""
    used: set[int] = set()
    children = [s for s in entry.subentries.values() if s.subentry_type == SUB_CHILD]
    for s in children:
        n = int(s.data.get(CONF_NUMBER) or 0)
        if n:
            used.add(n)
    for s in entry.subentries.values():
        if s.subentry_type in TITLES and s.title != TITLES[s.subentry_type]:
            hass.config_entries.async_update_subentry(entry, s, title=TITLES[s.subentry_type])
    for s in children:
        data = dict(s.data)
        if not data.get(CONF_NUMBER):
            data[CONF_NUMBER] = next(i for i in range(1, 100) if i not in used)
            used.add(data[CONF_NUMBER])
        data.setdefault(CONF_ID_PART, data[CONF_SLUG])
        title = child_title(data[CONF_NUMBER], data[CONF_NAME])
        if data != dict(s.data) or s.title != title:
            hass.config_entries.async_update_subentry(entry, s, data=data, title=title)
