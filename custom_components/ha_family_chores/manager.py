"""The chore chart: state, storage, schedule, approval and payout."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import datetime as dt
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .const import (
    ACTION_PREFIX,
    CONF_CHORES,
    CONF_ID_PART,
    CONF_NUMBER,
    ALL_KIDS,
    CONF_ICON,
    CONF_KIDS,
    CONF_NAME,
    CONF_RATE_CENTS,
    CONF_SLUG,
    CONF_START_BANK,
    CONF_WEIGHT,
    DEFAULT_ICON,
    DEFAULT_MESSAGE,
    DEFAULT_SETTINGS,
    DEFAULT_TITLE,
    DOMAIN,
    HISTORY_DAYS,
    NOTIFY_TAG,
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
    SIGNAL_UPDATE,
    ST_APPROVED,
    ST_DECLINED,
    ST_NOTHING,
    ST_PAID,
    ST_REMINDER,
    ST_SENT,
    ST_SKIPPED,
    ST_WAITING,
    STORAGE_KEY,
    STORAGE_VERSION,
    SUB_CHILD,
    SUB_GENERAL,
    SUB_KID_CHORES,
    SUB_SETTINGS,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class Child:
    slug: str            # internal key (storage, unique IDs) — never changes
    name: str
    subentry_id: str
    start_rate: float
    start_bank: float
    id_part: str = ""    # entity IDs: family_chores_<id_part>_… (changes when renamed with Change IDs)
    number: int = 0      # Kid 1–9


@dataclass
class Chore:
    slug: str
    name: str
    icon: str
    weight: float
    subentry_id: str
    kids: list[str] = field(default_factory=list)   # kid chores: child slugs (resolved)


def parse_time(value: str) -> dt.time:
    parts = [int(p) for p in str(value).split(":")]
    while len(parts) < 3:
        parts.append(0)
    return dt.time(parts[0], parts[1], parts[2])


def time_problem(approval: str, payout: str, reminder_minutes: int, require_approval: bool,
                 reminder: bool) -> str | None:
    """Why these times can't work together, or None. Shared by the gear menu, the Repair and the device."""
    a, p = parse_time(approval), parse_time(payout)
    if not require_approval:
        return None
    if a >= p:
        return "approval_after_payout"
    if reminder:
        r = (dt.datetime.combine(dt.date(2000, 1, 2), p) - dt.timedelta(minutes=int(reminder_minutes))).time()
        if r <= a or r >= p:
            return "reminder_out_of_range"
    return None


def gkey(chore: str) -> str:
    return f"g:{chore}"


def kkey(chore: str, child: str) -> str:
    return f"k:{chore}:{child}"


class ChoresManager:
    """Everything the entities show lives here and in .storage."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.store: Store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry.entry_id}")
        self.data: dict[str, Any] = {}
        self.children: dict[str, Child] = {}
        self.general: dict[str, Chore] = {}
        self.kid_chores: dict[str, Chore] = {}
        self.general_sub_id: str | None = None
        self.kid_sub_id: str | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._timers: list[CALLBACK_TYPE] = []
        self.signal = SIGNAL_UPDATE.format(entry.entry_id)

    # ── Loading ──────────────────────────────────────────────────────
    def read_subentries(self) -> None:
        self.children.clear()
        self.general.clear()
        self.kid_chores.clear()
        self.general_sub_id = self.kid_sub_id = self.settings_sub_id = None
        for sub in self.entry.subentries.values():
            d = sub.data
            if sub.subentry_type == SUB_CHILD:
                self.children[d[CONF_SLUG]] = Child(
                    d[CONF_SLUG], d[CONF_NAME], sub.subentry_id,
                    float(d.get(CONF_RATE_CENTS, 10)) / 100, float(d.get(CONF_START_BANK, 0)),
                    d.get(CONF_ID_PART) or d[CONF_SLUG], int(d.get(CONF_NUMBER) or 0))
            elif sub.subentry_type == SUB_SETTINGS:
                self.settings_sub_id = sub.subentry_id
            elif sub.subentry_type == SUB_GENERAL:
                self.general_sub_id = sub.subentry_id
                for c in d.get(CONF_CHORES) or []:
                    self.general[c[CONF_SLUG]] = Chore(
                        c[CONF_SLUG], c[CONF_NAME], c.get(CONF_ICON) or DEFAULT_ICON,
                        float(c.get(CONF_WEIGHT, 1)), sub.subentry_id)
            elif sub.subentry_type == SUB_KID_CHORES:
                self.kid_sub_id = sub.subentry_id
        for sub in self.entry.subentries.values():
            if sub.subentry_type == SUB_KID_CHORES:
                for c in sub.data.get(CONF_CHORES) or []:
                    kids = list(c.get(CONF_KIDS) or [ALL_KIDS])
                    resolved = list(self.children) if ALL_KIDS in kids else [k for k in kids if k in self.children]
                    self.kid_chores[c[CONF_SLUG]] = Chore(
                        c[CONF_SLUG], c[CONF_NAME], c.get(CONF_ICON) or DEFAULT_ICON,
                        float(c.get(CONF_WEIGHT, 1)), sub.subentry_id, resolved)

    async def async_load(self) -> None:
        self.read_subentries()
        stored = await self.store.async_load() or {}
        self.data = {
            "settings": {**DEFAULT_SETTINGS, **stored.get("settings", {})},
            "weights": stored.get("weights", {}),
            "done": stored.get("done", {}),
            "rates": stored.get("rates", {}),
            "bank": stored.get("bank", {}),
            "tokens": stored.get("tokens", {}),
            "extra": stored.get("extra", {}),
            "transfer": stored.get("transfer", {}),
            "transfer_mode": stored.get("transfer_mode", {}),
            "children": stored.get("children", {}),
            "day": stored.get("day", {}),
            "last_payout": stored.get("last_payout"),
            "history": stored.get("history", []),
            "archive": stored.get("archive", []),
            "seeded": stored.get("seeded", False),
        }
        if not self.data["seeded"]:
            self._seed_from_import(self.entry.data.get("import") or {})
            self.data["seeded"] = True
        self._sync_children()
        if not self.data["day"].get("for"):
            self._new_day()
        self.save()

    def _seed_from_import(self, seed: dict[str, Any]) -> None:
        """First load only: values brought over from the old chores helpers."""
        for key in ("weights", "rates", "bank", "tokens", "extra"):
            for k, v in (seed.get(key) or {}).items():
                try:
                    self.data[key][k] = float(v)
                except (TypeError, ValueError):
                    pass
        for key in (SET_APPROVAL_TIME, SET_PAYOUT_TIME):
            if seed.get(key):
                try:
                    self.data["settings"][key] = parse_time(seed[key]).strftime("%H:%M:%S")
                except ValueError:
                    pass
        if seed:
            self.log("history", what="import", detail="Values imported from the chores helpers")

    def _sync_children(self) -> None:
        """Start new children's money; archive children that were deleted."""
        known: dict[str, str] = self.data["children"]
        for slug, child in self.children.items():
            if slug not in known:
                self.data["bank"].setdefault(slug, child.start_bank)
                self.data["rates"].setdefault(slug, child.start_rate)
                self.data["tokens"].setdefault(slug, 0.0)
                self.data["extra"].setdefault(slug, 0.0)
                if child.start_bank:
                    self.log("history", what="adjust_bank", child=slug, amount=child.start_bank,
                             detail="Starting bank")
            known[slug] = child.name
        for slug in [s for s in known if s not in self.children]:
            name = known.pop(slug)
            bank = self.data["bank"].pop(slug, 0.0)
            tokens = self.data["tokens"].pop(slug, 0.0)
            self.data["rates"].pop(slug, None)
            self.data["extra"].pop(slug, None)
            self.data["transfer"].pop(slug, None)
            self.data["transfer_mode"].pop(slug, None)
            for d in ("done", "weights"):
                for k in [k for k in self.data[d] if k.startswith("k:") and k.endswith(f":{slug}")]:
                    self.data[d].pop(k)
            self.data["archive"].append({"child": slug, "name": name, "bank": bank, "tokens": tokens,
                                         "removed": dt_util.now().isoformat()})
            self.log("history", what="child_removed", child=slug, amount=bank,
                     detail=f"{name} removed — ${bank:.2f} and a {tokens:g}-token bank archived")
            self.logbook(f"{name} was removed from the chore chart (${bank:.2f} and {tokens:g} tokens archived)")

    def save(self) -> None:
        self.store.async_delay_save(lambda: self.data, 1)

    async def async_flush(self) -> None:
        await self.store.async_save(self.data)

    # ── Start / stop ─────────────────────────────────────────────────
    async def async_start(self) -> None:
        self._unsubs.append(self.hass.bus.async_listen("mobile_app_notification_action", self._on_action))
        self.schedule()
        await self.async_check_missed()

    @callback
    def async_stop(self) -> None:
        for u in self._unsubs + self._timers:
            u()
        self._unsubs.clear()
        self._timers.clear()

    @callback
    def schedule(self) -> None:
        for u in self._timers:
            u()
        self._timers.clear()
        a = parse_time(self.setting(SET_APPROVAL_TIME))
        p = parse_time(self.setting(SET_PAYOUT_TIME))
        self._timers.append(async_track_time_change(
            self.hass, self._at_approval, hour=a.hour, minute=a.minute, second=a.second))
        self._timers.append(async_track_time_change(
            self.hass, self._at_payout, hour=p.hour, minute=p.minute, second=p.second))
        r = self.reminder_time()
        self._timers.append(async_track_time_change(
            self.hass, self._at_reminder, hour=r.hour, minute=r.minute, second=r.second))

    def reminder_time(self) -> dt.time:
        p = parse_time(self.setting(SET_PAYOUT_TIME))
        base = dt.datetime.combine(dt.date(2000, 1, 2), p)
        return (base - dt.timedelta(minutes=int(self.setting(SET_REMINDER_MINUTES)))).time()

    def ids(self, child: str) -> str:
        """The child's part of entity IDs."""
        c = self.children.get(child)
        return c.id_part if c else child

    # ── Settings ─────────────────────────────────────────────────────
    def setting(self, key: str) -> Any:
        return self.data["settings"].get(key, DEFAULT_SETTINGS[key])

    def set_setting(self, key: str, value: Any) -> None:
        self.data["settings"][key] = value
        if key in (SET_APPROVAL_TIME, SET_PAYOUT_TIME, SET_REMINDER_MINUTES):
            self.schedule()
        if key == SET_PAYOUT_TIME:
            self.data["day"]["for"] = self._next_payout_date().isoformat()
        self.changed()

    def time_problems(self) -> list[str]:
        """Settings that can't work together (shown as a Repair)."""
        problem = time_problem(self.setting(SET_APPROVAL_TIME), self.setting(SET_PAYOUT_TIME),
                               int(self.setting(SET_REMINDER_MINUTES)), bool(self.setting(SET_REQUIRE_APPROVAL)),
                               bool(self.setting(SET_REMINDER)))
        return [problem] if problem else []

    # ── Values ───────────────────────────────────────────────────────
    def weight(self, key: str) -> float:
        if key in self.data["weights"]:
            return float(self.data["weights"][key])
        parts = key.split(":")
        chore = self.general.get(parts[1]) if parts[0] == "g" else self.kid_chores.get(parts[1])
        return chore.weight if chore else 1.0

    def set_weight(self, key: str, value: float) -> None:
        self.data["weights"][key] = float(value)
        self.changed()

    def is_done(self, key: str) -> bool:
        return bool(self.data["done"].get(key))

    def set_done(self, key: str, value: bool) -> None:
        self.data["done"][key] = bool(value)
        self.changed()

    def rate(self, child: str) -> float:
        return float(self.data["rates"].get(child, self.children[child].start_rate if child in self.children else 0))

    def set_rate(self, child: str, value: float) -> None:
        self.data["rates"][child] = float(value)
        self.changed()

    def bank(self, child: str) -> float:
        return round(float(self.data["bank"].get(child, 0)), 2)

    def token_bank(self, child: str) -> float:
        return float(self.data["tokens"].get(child, 0))

    def token_bank_value(self, child: str) -> float:
        return round(self.token_bank(child) * self.rate(child), 2)

    def transfer_amount(self, child: str) -> float:
        return float(self.data["transfer"].get(child, 0))

    def set_transfer_amount(self, child: str, value: float) -> None:
        self.data["transfer"][child] = float(value)
        self.changed()

    def transfer_mode(self, child: str) -> str:
        """'dollars' (default) or 'tokens' — what Transfer amount is in."""
        return self.data["transfer_mode"].get(child, "dollars")

    def set_transfer_mode(self, child: str, mode: str) -> None:
        if mode != self.transfer_mode(child):
            self.data["transfer_mode"][child] = mode
            self.data["transfer"][child] = 0.0     # a dollar amount means nothing as tokens, and back
            self.changed()

    def tokens_for_dollars(self, child: str, dollars: float) -> int:
        """Whole tokens needed to cover a dollar amount (rounded up)."""
        rate = self.rate(child)
        if rate <= 0:
            raise ValueError(f"{self.children[child].name}'s $ per token is $0.00 — set it first")
        return math.ceil(round(dollars / rate, 6))

    def preview(self, child: str) -> dict[str, Any]:
        """What Transfer to bank would do right now."""
        amount = self.transfer_amount(child)
        have = self.token_bank(child)
        if self.transfer_mode(child) == "dollars":
            dollars = round(amount, 2)
            try:
                tokens: float | None = self.tokens_for_dollars(child, dollars)
            except ValueError:
                tokens = None
        else:
            tokens, dollars = amount, round(amount * self.rate(child), 2)
        enough = tokens is not None and tokens <= have
        return {"mode": self.transfer_mode(child), "dollars": dollars, "tokens": tokens, "enough_tokens": enough,
                "token_bank_after": (have - tokens) if enough else None,
                "bank_after": round(self.bank(child) + dollars, 2) if enough else None}

    def transfer(self, child: str, tokens: float | None = None, reason: str | None = None, by: str | None = None,
                 dollars: float | None = None) -> float:
        """Token bank → $ bank. Give tokens (× $ per token) or dollars (tokens rounded up); neither = everything.

        Returns the dollars added to the bank.
        """
        name = self.children[child].name
        have = self.token_bank(child)
        if dollars is not None:
            dollars = round(float(dollars), 2)
            if dollars <= 0:
                raise ValueError(f"Set how many dollars of {name}'s tokens to transfer first")
            tokens = self.tokens_for_dollars(child, dollars)
            if tokens > have:
                raise ValueError(f"${dollars:.2f} takes {tokens} tokens, but {name} only has {have:g}")
        else:
            tokens = have if tokens is None else float(tokens)
            if tokens <= 0:
                raise ValueError(f"Set how many of {name}'s tokens to transfer first")
            if tokens > have:
                raise ValueError(f"{name} only has {have:g} tokens")
            dollars = round(tokens * self.rate(child), 2)
        self.data["tokens"][child] = have - tokens
        self.data["bank"][child] = round(self.bank(child) + dollars, 2)
        self.data["transfer"][child] = 0.0
        self.log("history", what="transfer", child=child, tokens=tokens, amount=dollars, detail=reason, by=by)
        self.logbook(f"{name} moved ${dollars:.2f} ({tokens:g} tokens) to the bank — bank now "
                     f"${self.bank(child):.2f}, {self.token_bank(child):g} tokens left")
        self.changed()
        return dollars

    def transfer_now(self, child: str, reason: str) -> float:
        """The Transfer to bank button: uses Transfer in + Transfer amount."""
        amount = self.transfer_amount(child)
        if self.transfer_mode(child) == "dollars":
            return self.transfer(child, reason=reason, dollars=amount if amount > 0 else 0)
        if amount <= 0:
            raise ValueError(f"Set how many of {self.children[child].name}'s tokens to transfer first")
        return self.transfer(child, tokens=amount, reason=reason)

    def extra(self, child: str) -> float:
        return float(self.data["extra"].get(child, 0))

    def set_extra(self, child: str, value: float) -> None:
        self.data["extra"][child] = float(value)
        self.changed()

    def adjust_bank(self, child: str, amount: float, reason: str, by: str | None = None) -> None:
        new = round(self.bank(child) + amount, 2)
        if new < 0:
            raise ValueError(f"{self.children[child].name}'s bank can't go below $0.00")
        self.data["bank"][child] = new
        self.log("history", what="adjust_bank", child=child, amount=round(amount, 2), detail=reason, by=by)
        self.logbook(f"{self.children[child].name}'s bank {'+' if amount >= 0 else '−'}${abs(amount):.2f} "
                     f"({reason}) — now ${new:.2f}")
        self.changed()

    def adjust_tokens(self, child: str, amount: float, reason: str, by: str | None = None) -> None:
        new = self.token_bank(child) + amount
        if new < 0:
            raise ValueError(f"{self.children[child].name}'s token bank can't go below 0")
        self.data["tokens"][child] = new
        self.log("history", what="adjust_tokens", child=child, amount=amount, detail=reason, by=by)
        self.logbook(f"{self.children[child].name}'s token bank {amount:+g} ({reason}) — now {new:g}")
        self.changed()

    # ── Maths ────────────────────────────────────────────────────────
    def kid_chores_for(self, child: str) -> list[Chore]:
        return [c for c in self.kid_chores.values() if child in c.kids]

    def general_tokens(self) -> float:
        return round(sum(self.weight(gkey(s)) for s in self.general if self.is_done(gkey(s))), 2)

    def tokens_today(self, child: str) -> float:
        own = sum(self.weight(kkey(c.slug, child)) for c in self.kid_chores_for(child)
                  if self.is_done(kkey(c.slug, child)))
        return round(own + self.general_tokens() + self.extra(child), 2)

    def earnings(self, child: str) -> float:
        """Today's tokens in dollars (what the approval request shows)."""
        return round(self.tokens_today(child) * self.rate(child), 2)

    def total_value(self, child: str) -> float:
        """Bank + token bank + today's tokens, all in dollars."""
        return round(self.bank(child) + (self.token_bank(child) + self.tokens_today(child)) * self.rate(child), 2)

    def anything_earned(self) -> bool:
        return any(self.tokens_today(c) > 0 for c in self.children)

    def totals_text(self) -> str:
        return ", ".join(f"{c.name} ${self.earnings(s):.2f}" for s, c in self.children.items())

    # ── Day state ────────────────────────────────────────────────────
    @property
    def day(self) -> dict[str, Any]:
        return self.data["day"]

    @property
    def status(self) -> str:
        return self.day.get("status", ST_WAITING)

    @property
    def approved(self) -> bool:
        return bool(self.day.get("approved"))

    def _next_payout_date(self) -> dt.date:
        now = dt_util.now()
        p = parse_time(self.setting(SET_PAYOUT_TIME))
        return now.date() if now.time() < p else now.date() + dt.timedelta(days=1)

    def _new_day(self) -> None:
        self.data["done"] = {}
        for c in self.children:
            self.data["extra"][c] = 0.0
        self.data["day"] = {"for": self._next_payout_date().isoformat(), "status": ST_WAITING,
                            "approved": False, "sent": False, "answered_by": None}

    def set_approved(self, value: bool, by: str | None) -> None:
        self.day["approved"] = bool(value)
        self.day["answered_by"] = by
        self.day["status"] = ST_APPROVED if value else ST_DECLINED
        self.log("history", what="approved" if value else "declined", by=by)
        self.logbook(f"Today's chore totals were {'approved' if value else 'declined'}" + (f" by {by}" if by else ""))
        self.changed()

    # ── Nightly flow ─────────────────────────────────────────────────
    async def _at_approval(self, _now: dt.datetime | None = None) -> None:
        if not self.setting(SET_AUTO_PAYOUT) or not self.setting(SET_REQUIRE_APPROVAL):
            return
        await self.async_send_approval(scheduled=True)

    async def async_send_approval(self, scheduled: bool = False, reminder: bool = False) -> None:
        if not reminder:
            self.day["approved"] = False
            self.day["answered_by"] = None
        if scheduled and self.setting(SET_ONLY_WHEN_NEEDED) and not self.anything_earned():
            self.day["status"] = ST_NOTHING
            self.changed()
            return
        title = self.entry.options.get(OPT_TITLE) or DEFAULT_TITLE
        if reminder:
            title = f"Reminder: {title}"
        message = (self.entry.options.get(OPT_MESSAGE) or DEFAULT_MESSAGE).replace("{totals}", self.totals_text())
        sent = 0
        for device_id in self.entry.options.get(OPT_APPROVERS) or []:
            short = device_id[:8]
            actions = [{"action": f"{ACTION_PREFIX}_YES_{self.entry.entry_id[:8]}_{short}", "title": "Yes"},
                       {"action": f"{ACTION_PREFIX}_NO_{self.entry.entry_id[:8]}_{short}", "title": "No"}]
            if await self._notify(device_id, title, message, actions):
                sent += 1
        self.day["sent"] = True
        self.day["status"] = ST_REMINDER if reminder else ST_SENT
        self.log("history", what="reminder" if reminder else "request", detail=f"Sent to {sent} phone(s)")
        self.changed()

    async def _at_reminder(self, _now: dt.datetime | None = None) -> None:
        if (self.setting(SET_AUTO_PAYOUT) and self.setting(SET_REQUIRE_APPROVAL) and self.setting(SET_REMINDER)
                and self.day.get("sent") and not self.day.get("answered_by")
                and self.status in (ST_SENT, ST_REMINDER)):
            await self.async_send_approval(reminder=True)

    async def _at_payout(self, _now: dt.datetime | None = None) -> None:
        if not self.setting(SET_AUTO_PAYOUT):
            return
        await self.async_payout(manual=False)

    async def async_payout(self, manual: bool, reason_if_skipped: str | None = None) -> None:
        """Pay (if allowed), then clear the day either way."""
        when = dt_util.now()
        for_date = self.day.get("for")
        must_approve = self.setting(SET_REQUIRE_APPROVAL)
        paid: dict[str, dict[str, float]] = {}
        if reason_if_skipped:
            ok, why = False, reason_if_skipped
        elif not must_approve or self.approved:
            ok, why = True, None
        elif self.status == ST_DECLINED:
            ok, why = False, "declined"
        elif self.status == ST_NOTHING or not self.anything_earned():
            ok, why = False, "nothing to approve"
        else:
            ok, why = False, "not approved"
        if ok:
            for slug, child in self.children.items():
                toks, amt = self.tokens_today(slug), self.earnings(slug)
                if toks == 0:
                    continue
                self.data["tokens"][slug] = self.token_bank(slug) + toks
                paid[slug] = {"tokens": toks, "value": amt}
                self.log("history", what="payout", child=slug, tokens=toks, value=amt,
                         by=self.day.get("answered_by"), detail="Pay now" if manual else None)
                self.logbook(f"{child.name} earned {toks:g} tokens (${amt:.2f}) — token bank now "
                             f"{self.token_bank(slug):g}"
                             + (f", approved by {self.day['answered_by']}" if self.day.get("answered_by") else ""))
            status = ST_PAID
        else:
            self.log("history", what="skipped", detail=why)
            self.logbook(f"Chore payout skipped ({why}) — today's chores were cleared")
            status = ST_SKIPPED
        self.data["last_payout"] = {"time": when.isoformat(), "for": for_date, "status": status,
                                    "reason": why, "paid": paid, "by": self.day.get("answered_by")}
        summary = (", ".join(f"{self.children[s].name} {v['tokens']:g} tokens (${v['value']:.2f})"
                             for s, v in paid.items()) or "nothing earned") if ok else f"skipped ({why})"
        self._new_day()
        self.day["status"] = status
        self.data["day"]["last_run"] = for_date
        self.changed()
        await self._clear_phones()
        if self.entry.options.get(OPT_SUMMARY):
            for device_id in self._answer_recipients():
                await self._notify(device_id, "Chore Payout", f"Payout {summary}.")

    async def async_reset_today(self) -> None:
        self.log("history", what="reset", detail="Today reset by hand (nothing paid)")
        self.logbook("Today's chores were reset by hand (nothing paid)")
        self._new_day()
        self.changed()
        await self._clear_phones()

    async def async_check_missed(self) -> None:
        """After a restart: pay a payout that was missed today, or skip an older day."""
        if not self.setting(SET_AUTO_PAYOUT):
            return
        today = dt_util.now().date()
        try:
            for_date = dt.date.fromisoformat(self.day.get("for"))
        except (TypeError, ValueError):
            return
        p = parse_time(self.setting(SET_PAYOUT_TIME))
        if for_date < today:
            await self.async_payout(manual=False, reason_if_skipped="HA was offline at payout time")
        elif for_date == today and dt_util.now().time() >= p:
            _LOGGER.info("Running today's payout, missed while HA was offline")
            await self.async_payout(manual=False)

    # ── Notifications ────────────────────────────────────────────────
    def _answer_recipients(self) -> list[str]:
        return list(self.entry.options.get(OPT_ANSWER_RECIPIENTS) or self.entry.options.get(OPT_APPROVERS) or [])

    def notify_service(self, device_id: str) -> str | None:
        device = dr.async_get(self.hass).async_get(device_id)
        if not device:
            return None
        entry = self.hass.config_entries.async_get_entry(device.config_entry_id)
        if entry and entry.domain == "mobile_app":
            svc = f"mobile_app_{slugify(entry.data.get('device_name') or device.name or '')}"
            if self.hass.services.has_service("notify", svc):
                return svc
        return None

    def person_for_device(self, device_id: str) -> str:
        device = dr.async_get(self.hass).async_get(device_id)
        if not device:
            return "Someone"
        entry = self.hass.config_entries.async_get_entry(device.config_entry_id)
        user_id = entry.data.get("user_id") if entry and entry.domain == "mobile_app" else None
        if user_id:
            for st in self.hass.states.async_all("person"):
                if st.attributes.get("user_id") == user_id:
                    return st.name
        return device.name_by_user or device.name or "Someone"

    async def _notify(self, device_id: str, title: str, message: str,
                      actions: list[dict[str, str]] | None = None) -> bool:
        svc = self.notify_service(device_id)
        if not svc:
            _LOGGER.warning("No notify service for device %s — is the companion app still set up?", device_id)
            return False
        data: dict[str, Any] = {"tag": NOTIFY_TAG}
        if actions:
            data["actions"] = actions
        try:
            await self.hass.services.async_call("notify", svc, {"title": title, "message": message, "data": data},
                                                blocking=True)
            return True
        except Exception as err:  # noqa: BLE001 — one phone failing must not stop the others
            _LOGGER.warning("Couldn't notify %s: %s", svc, err)
            return False

    async def _clear_phones(self) -> None:
        devices = set(self.entry.options.get(OPT_APPROVERS) or []) | set(self._answer_recipients())
        for device_id in devices:
            svc = self.notify_service(device_id)
            if svc:
                try:
                    await self.hass.services.async_call(
                        "notify", svc, {"message": "clear_notification", "data": {"tag": NOTIFY_TAG}}, blocking=True)
                except Exception:  # noqa: BLE001
                    pass

    async def _on_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        prefix = f"{ACTION_PREFIX}_"
        if not action.startswith(prefix):
            return
        try:
            answer, entry_short, dev_short = action[len(prefix):].split("_", 2)
        except ValueError:
            return
        if entry_short != self.entry.entry_id[:8] or answer not in ("YES", "NO"):
            return
        device_id = next((d for d in self.entry.options.get(OPT_APPROVERS) or [] if d[:8] == dev_short), None)
        if not device_id:
            return
        who = self.person_for_device(device_id)
        yes = answer == "YES"
        self.set_approved(yes, who)
        msg = f"{who} {'approved' if yes else 'did not approve'} today's chore totals."
        for d in self._answer_recipients():
            await self._notify(d, "Chore Approval Result", msg)

    # ── History / logbook ────────────────────────────────────────────
    def log(self, _kind: str, **item: Any) -> None:
        item = {k: v for k, v in item.items() if v is not None}
        item["time"] = dt_util.now().isoformat()
        hist = self.data["history"]
        hist.append(item)
        cutoff = (dt_util.now() - dt.timedelta(days=HISTORY_DAYS)).isoformat()
        while hist and hist[0].get("time", "") < cutoff:
            hist.pop(0)

    def logbook(self, message: str) -> None:
        if self.hass.services.has_service("logbook", "log"):
            self.hass.async_create_task(self.hass.services.async_call(
                "logbook", "log", {"name": "HA Family Chores", "message": message, "domain": DOMAIN}))

    def history(self, child: str | None, days: int) -> list[dict[str, Any]]:
        cutoff = (dt_util.now() - dt.timedelta(days=days)).isoformat()
        return [h for h in self.data["history"] if h.get("time", "") >= cutoff
                and (child is None or h.get("child") in (None, child))]

    # ── Updates ──────────────────────────────────────────────────────
    @callback
    def changed(self) -> None:
        self.save()
        async_dispatcher_send(self.hass, self.signal)

    # ── Lookups for services ─────────────────────────────────────────
    def find_child(self, value: str) -> str:
        v = str(value).strip().lower()
        for slug, c in self.children.items():
            if v in (slug, c.name.lower()):
                return slug
        raise ValueError(f"No child called '{value}'")


Listener = Callable[[], None]
