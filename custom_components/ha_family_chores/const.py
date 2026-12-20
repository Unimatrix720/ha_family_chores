"""Constants for HA Family Chores."""

from __future__ import annotations

DOMAIN = "ha_family_chores"
NAME = "HA Family Chores"
VERSION = "0.1.5"
MIN_HA_VERSION = "2026.11.0"   # also in hacs.json
PREFIX = "family_chores"          # every entity ID starts with this

STORAGE_VERSION = 1
STORAGE_KEY = DOMAIN

# Subentry types
SUB_CHILD = "child"
SUB_SETTINGS = "general_settings"  # one fixed entry holding the settings device (0.1.4)
SUB_GENERAL = "general_chores"     # one fixed entry holding every general chore
SUB_KID_CHORES = "kid_chores"      # one fixed entry holding every kid chore
OLD_SUB_GENERAL = "general_chore"  # 0.1.0: one entry per chore (converted on startup)
OLD_SUB_KID_CHORE = "kid_chore"
ALL_KIDS = "all"
CONF_CHORES = "chores"
CONF_ID_PART = "id_part"          # the child's part of entity IDs (family_chores_<id_part>_…)
CONF_NUMBER = "number"            # Kid 1–9: the order of the child rows
CONF_CHANGE_IDS = "change_ids"
CONF_APPLY_ALL = "apply_all"

TITLES = {"general_settings": "1. General Settings", "general_chores": "2. General Chores",
          "kid_chores": "3. Kid Chores"}


def child_title(number: int, name: str) -> str:
    return f"Kid {number} {name}"

# Subentry data keys
CONF_NAME = "name"
CONF_SLUG = "slug"
CONF_ICON = "icon"
CONF_WEIGHT = "weight"
CONF_RATE_CENTS = "rate_cents"
CONF_START_BANK = "start_bank"
CONF_KIDS = "kids"

# Options (Configure → notifications)
OPT_APPROVERS = "approvers"
OPT_ANSWER_RECIPIENTS = "answer_recipients"
OPT_TITLE = "title"
OPT_MESSAGE = "message"
OPT_SUMMARY = "summary"

DEFAULT_TITLE = "Chore Approval Needed"
DEFAULT_MESSAGE = "{totals}. Is this accurate?"

# Settings kept in storage (edited from the settings device)
SET_APPROVAL_TIME = "approval_time"
SET_PAYOUT_TIME = "payout_time"
SET_REQUIRE_APPROVAL = "require_approval"
SET_ONLY_WHEN_NEEDED = "only_notify_when_needed"
SET_REMINDER = "reminder"
SET_REMINDER_MINUTES = "reminder_minutes"
SET_AUTO_PAYOUT = "auto_payout"

DEFAULT_SETTINGS = {
    SET_APPROVAL_TIME: "20:00:00",
    SET_PAYOUT_TIME: "21:00:00",
    SET_REQUIRE_APPROVAL: True,
    SET_ONLY_WHEN_NEEDED: True,
    SET_REMINDER: True,
    SET_REMINDER_MINUTES: 15,
    SET_AUTO_PAYOUT: True,
}

# Status values (sensor.family_chores_status)
ST_WAITING = "waiting"
ST_NOTHING = "nothing_to_approve"
ST_SENT = "approval_sent"
ST_REMINDER = "reminder_sent"
ST_APPROVED = "approved"
ST_DECLINED = "declined"
ST_PAID = "paid"
ST_SKIPPED = "skipped"
STATUSES = [ST_WAITING, ST_NOTHING, ST_SENT, ST_REMINDER, ST_APPROVED, ST_DECLINED, ST_PAID, ST_SKIPPED]

NOTIFY_TAG = "ha_family_chores"
ACTION_PREFIX = "HA_FAMILY_CHORES"

HISTORY_DAYS = 365

# Old installer-made automations that would pay twice (Repair while they're on)
OLD_AUTOMATION_IDS = ("chores_nightly_payout", "home_chores_approval")

SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"

DEFAULT_ICON = "mdi:checkbox-marked-circle-outline"
