"""Keep the subentries in the 0.1.1 layout.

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
    CONF_SLUG,
    DOMAIN,
    OLD_SUB_GENERAL,
    OLD_SUB_KID_CHORE,
    SUB_CHILD,
    SUB_GENERAL,
    SUB_KID_CHORES,
)

_LOGGER = logging.getLogger(__name__)

TITLES = {SUB_GENERAL: "General Chores", SUB_KID_CHORES: "Kid Chores"}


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

    if not (old_general or old_kid):
        return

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

