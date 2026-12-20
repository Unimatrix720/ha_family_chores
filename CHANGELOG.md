# Changelog

## 0.1.5
- **Needs Home Assistant 2026.11 or newer.** HACS won't offer this version to older installs, and on an older Home Assistant setup stops with a clear message.
- **Settings menu behind the gear.** **Configure** and the ⚙ on **1. General Settings** now open a menu: **Schedule & approval** (times, Require approval, Only notify when needed, Auto payout, Reminder and its minutes) and **Notifications**. The settings also stay on the HA Family Chores device page; both places change the same values. The times are checked before saving.
- **No phones yet?** The Notifications form says how to add one (the Home Assistant Companion app, signed in to this Home Assistant), and it can still be saved with no phones. The approver Repair says the same.
- Uses Home Assistant's newer device calls, so the deprecation warnings in the log are gone (they would have stopped working in HA 2027.8–2027.10). This includes the phone lookup for notifications. Nothing changes for your devices or entities.

## 0.1.4
- **Rows in order** on the integration page: **1. General Settings**, **2. General Chores**, **3. Kid Chores**, then **Kid 1 Trustin**, **Kid 2 Faith**, …. The settings device now has its own row, with its ⚙ opening the notifications. Add child / Edit child have a **Kid number** (1–9).
- **Edit child → Also change entity IDs** (on by default): renaming a child moves all of their entity IDs to the new name, keeping values and history. Refused if the new IDs are taken.
- **Default weight** for kid chores, editable in Edit, with **Also set every kid's weight to this now** (on by default). General chores get **Weight** in Edit.
- The chore number entities are called **weight** again: "Mow Lawn weight", `number.family_chores_trustin_mow_lawn_weight` (was `…_tokens`). Renamed automatically on upgrade.

## 0.1.3
- **Transfer to bank in dollars or tokens.** New **Transfer in** dropdown per child, with **Dollars** as the default. In Dollars mode, the Bank gets exactly the amount and the tokens taken are rounded up to a whole token. The `transfer_tokens` action takes `dollars` too.
- **Transfer preview** sensor per child: the tokens that will be taken (Dollars mode) or the dollars that will be added (Tokens mode), plus whether there are enough tokens.
- **Two devices per child:** **Trustin** (money and tokens) and **Trustin Chores** (chore switches, chore tokens, extra tokens, tokens today). Entity IDs are unchanged; existing entities move automatically.
- Chore tokens and extra tokens go up to **1000**.
- Number boxes show just the value (no "8tokens" / "50$"). Sensors keep their units.
- **Fix buttons on every Repair:** pick the approver phones (or turn off approval), turn off the old chores automations, or fix the approval/payout/reminder times.

## 0.1.2
- **Points are now tokens.** A chore is worth tokens; "Points today" → **Tokens today**, "Extra points" → **Extra tokens**, "$ per point" → **$ per token**, and the saved-up total is the **Token bank**.
- **The nightly payout adds tokens to the Token bank** instead of paying money. The approval notification still shows each kid's day in dollars.
- **Transfer to bank:** set a child's **Transfer amount** and press **Transfer to bank** to move tokens into the $ bank at their $ per token, to the penny. There's also a `transfer_tokens` action (leave `tokens` out to move everything).
- New **Token bank value** ($) sensor. **Bank + today** is now **Total value**: bank + everything in tokens, in dollars.
- Chore tokens can go up to 100 (was 10).
- Entity IDs renamed to match (e.g. `number.family_chores_trustin_token_bank`, `sensor.family_chores_trustin_tokens_today`, `number.family_chores_trustin_make_bed_tokens`). Existing entities are renamed automatically on upgrade, keeping their values and history.

## 0.1.1
- **New layout on the integration page:** one **General Chores** row and one **Kid Chores** row, each with a ⚙ menu to add, edit or remove chores, instead of one row per chore. In 0.1.0, the child and General Chores devices jumped to whichever chore was added last.
- Each child's chore switches and weights now belong to that child's row, so every device sits under exactly one row.
- A **Kid Chores** device with a sensor listing each kid chore and who has it.
- Earnings today and Bank + today now record long-term statistics (history graphs).
- Upgrading from 0.1.0 converts the chore rows automatically. Entity IDs, names, values and dashboards are unchanged.

## 0.1.0 — first pre-release
- A device per child, a General Chores device and an HA Family Chores settings device.
- Add, rename and delete children, general chores and kid chores from the integration page (subentries). Kid chores can go to all kids (and kids added later) or to picked kids.
- Points, earnings and bank + today sensors; weights and $ per point on the device pages; bank, tokens and extra points.
- Nightly parent approval sent to chosen phones with Yes/No buttons, handled inside the integration. *Only notify when needed* (on by default) and an optional reminder a set number of minutes before payout.
- Nightly payout into banks and tokens when approved (or when approval is off); a decline, no answer or nothing earned skips it. The day is cleared either way.
- A missed payout runs on startup if HA comes back the same evening; an older day is skipped and logged.
- Banks, tokens and a year of history kept in the integration's own storage; logbook entries; Adjust bank / Adjust tokens / Get history actions.
- One-time import from the chores installer's `chores_*` helpers, and a Repair while the old chores automations are still on.
