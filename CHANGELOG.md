# Changelog

## 0.1.0 — first pre-release
- A device per child, a General Chores device and an HA Family Chores settings device.
- Add, rename and delete children, general chores and kid chores from the integration page (subentries). Kid chores can go to all kids (and kids added later) or to picked kids.
- Points, earnings and bank + today sensors; weights and $ per point on the device pages; bank, tokens and extra points.
- Nightly parent approval sent to chosen phones with Yes/No buttons, handled inside the integration. *Only notify when needed* (on by default) and an optional reminder a set number of minutes before payout.
- Nightly payout into banks and tokens when approved (or when approval is off); a decline, no answer or nothing earned skips it. The day is cleared either way.
- A missed payout runs on startup if HA comes back the same evening; an older day is skipped and logged.
- Banks, tokens and a year of history kept in the integration's own storage; logbook entries; Adjust bank / Adjust tokens / Get history actions.
- One-time import from the chores installer's `chores_*` helpers, and a Repair while the old chores automations are still on.
