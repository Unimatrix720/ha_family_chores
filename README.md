# HA Family Chores

A kids' chore chart for Home Assistant. Each chore is worth tokens. Every night a parent approves the day from their phone, and each child's tokens go into their **Token bank**. Whenever you like, you transfer tokens from the Token bank into the child's **Bank** (real money, to the penny) at their $ per token. Shared chores live on a General Chores device.

Everything is inside the integration. There are no helpers, automations, scripts, template sensors or YAML to maintain.

> **Pre-release.** Try it on your own Home Assistant first.

## What you get

| Device | What's on it |
|---|---|
| **HA Family Chores** | Approval time, payout time, require approval, only notify when needed, reminder and its minutes, auto payout, approved today, status, last payout; buttons for Send approval now, Pay now and Reset today |
| **General Chores** | A switch and a tokens number for each shared chore, plus today's general tokens. A checked general chore gives its tokens to **every** kid |
| **One per child** | A switch and a tokens number for each of their chores; tokens today, extra tokens, token bank; $ per token, earnings today ($), token bank value ($), bank ($), total value ($); transfer amount and a **Transfer to bank** button |

Every entity ID starts with `family_chores_`, e.g. `switch.family_chores_trustin_make_bed` and `sensor.family_chores_trustin_earnings_today`.

## Install

1. In HACS, go to ⋮ → **Custom repositories** and add `https://github.com/Unimatrix720/ha_family_chores` as an **Integration**.
2. Install **HA Family Chores**, then restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → HA Family Chores**.

Needs Home Assistant 2025.3 or newer. The integration icon shows on 2026.3 or newer.

## Set it up

The integration's page shows one row per part of the chart:

| Row | Device | ⚙ (gear) |
|---|---|---|
| **HA Family Chores** | Settings | **Configure** → notifications |
| **General Chores** | General Chores | **Add / Edit / Remove a general chore** (name, icon, tokens) |
| **Kid Chores** | Kid Chores (lists the kid chores and who has each) | **Add / Edit / Remove a kid chore**. Pick **All kids** (children added later get it too) or only some kids; Edit lets you untick a kid |
| **One per child** | That child | Rename |

- **+ Add child** (bottom of the page): name, cents per token (14 = $0.14) and a starting bank. The **+ Add general chores / kid chores** buttons there only say "already set up". Use those rows' gears instead.
- Renaming keeps entity IDs, so dashboards keep working.
- Deleting a child (⋮ → Delete) saves their bank, tokens and history to an archive first.
- A chore's tokens and each child's $ per token are only starting values. Change them afterwards in each device's **Configuration** section.

### Notifications

**Configure** (on the integration's page) sets:

- **Approvers**: the phones that get the nightly request with **Yes** / **No** buttons.
- **Tell about the answer**: who hears "Charity approved today's chore totals." If you leave this empty, the approvers are told.
- The request title and message. `{totals}` becomes what each kid earned today in dollars, e.g. `Trustin $0.84, Faith $1.20`.
- An optional summary after each payout.

Approvers are picked from the Home Assistant Companion app on each phone (Android or iPhone).

## How a night works

1. **Approval time** (default 20:00). The request is sent to the approvers. With **Only notify when needed** on (the default), it's only sent if something was earned today: a chore checked, or extra tokens above 0. Turn it off to get the request every night, even at $0.00.
2. **Reminder** (optional, default 15 minutes before payout). If nobody has answered, the request is sent again.
3. **Yes / No.** Either parent's answer counts, and the last answer before payout wins. **Approved today** can also be switched on from the dashboard.
4. **Payout time** (default 21:00). If the day is approved, or **Require approval** is off, each kid's tokens for the day go into their **Token bank**. No money moves at night. If it was declined, nobody answered, or nothing was earned, the payout is skipped. **Either way, the day is cleared**: chores unchecked, extra tokens back to 0.

### Moving tokens to the bank

Whenever you decide, set a child's **Transfer amount** (tokens; the +/− buttons work) and press **Transfer to bank**. Those tokens leave the Token bank, and `tokens × $ per token` is added to the Bank, to the penny. You can't transfer more tokens than they have. The `ha_family_chores.transfer_tokens` action does the same from a script; leave `tokens` out to move the whole Token bank.

If Home Assistant was off at payout time, the payout runs when HA starts again that same evening. If it comes back after midnight, that day is skipped and recorded.

Turn off **Auto payout** to pause the nightly schedule.

## Actions

| Action | Use |
|---|---|
| `ha_family_chores.pay_now` | Run the nightly payout now (tokens into the token banks), under the same approval rules |
| `ha_family_chores.send_approval` | Send the request now |
| `ha_family_chores.reset_today` | Clear today without paying |
| `ha_family_chores.adjust_bank` | `child`, `amount` (negative to take money out), `reason` |
| `ha_family_chores.adjust_tokens` | Token bank: `child`, `amount` (negative to take tokens out), `reason` |
| `ha_family_chores.transfer_tokens` | `child`, `tokens` (empty = all), `reason`: token bank → $ bank |
| `ha_family_chores.get_history` | Payouts, skips, approvals and adjustments (returns a response) |

Banks, token banks and a year of history are kept in the integration's own storage, and every payout and adjustment also appears in the logbook. Editing a bank on the dashboard is recorded as an adjustment.

## Moving from the chores installer (`chores_*` helpers)

If the chores installer's helpers are found during setup, you're asked whether to **import** them. Kids, general chores, kid chores, chore tokens (weights), $ per token (rates), banks, token banks, extra tokens and both times come across. Nothing old is changed or deleted.

After the import:
1. In **Configure**, choose the approver phones.
2. Turn off **Chores Nightly Payout** and **Chores Parent Approval**. A Repair reminds you while either is on, so nobody is paid twice.
3. Point your dashboard at the new `family_chores_` entities (examples below).
4. Once you're happy, delete the old `chores_*` helpers, template sensors and automations.

## Dashboard examples

### A kid (copy it for each child and change `trustin` / `Trustin`)

```yaml
type: grid
cards:
  - type: heading
    heading: Trustin
    heading_style: title
  - type: tile
    entity: sensor.family_chores_trustin_tokens_today
    name: Tokens Today
    vertical: false
    features_position: bottom
    grid_options:
      rows: 1
  - type: tile
    entity: number.family_chores_trustin_bank
    name: Current Money
    icon: mdi:currency-usd
    vertical: false
    features_position: bottom
    tap_action:
      action: none
    icon_tap_action:
      action: none
  - type: tile
    entity: sensor.family_chores_trustin_total
    name: Total Value
    vertical: false
    features_position: bottom
  - type: tile
    entity: number.family_chores_trustin_rate
    name: $ Per Token
    vertical: false
    features_position: bottom
    tap_action:
      action: none
  - type: entities
    title: Trustin Chores
    state_color: true
    entities:
      - entity: switch.family_chores_trustin_make_bed
        name: Make Bed
      - entity: switch.family_chores_trustin_brush_teeth_morning
        name: Brush Teeth Morning
      - entity: switch.family_chores_trustin_bedroom
        name: Bedroom
      - entity: switch.family_chores_trustin_laundry
        name: Laundry
      - entity: switch.family_chores_trustin_school
        name: School
      - entity: switch.family_chores_trustin_read
        name: Read
      - entity: switch.family_chores_trustin_dishes
        name: Dishes
      - entity: switch.family_chores_trustin_brush_teeth_evening
        name: Brush Teeth Evening
  - type: tile
    entity: number.family_chores_trustin_extra_tokens
    name: Extra Tokens
    vertical: false
    features_position: inline
    features:
      - type: numeric-input
        style: buttons  - type: tile
    entity: number.family_chores_trustin_token_bank
    name: Token Bank
    vertical: false
    features_position: bottom
    tap_action:
      action: none
  - type: tile
    entity: number.family_chores_trustin_transfer_amount
    name: Transfer Tokens
    vertical: false
    features_position: inline
    features:
      - type: numeric-input
        style: buttons
  - type: tile
    entity: button.family_chores_trustin_transfer_to_bank
    name: Transfer to Bank
    vertical: false
```

### General chores

```yaml
type: grid
cards:
  - type: heading
    heading: General
    heading_style: title
  - type: tile
    entity: sensor.family_chores_general_tokens_today
    name: General Tokens Today
    vertical: false
    features_position: bottom
  - type: entities
    title: General Chores
    state_color: true
    entities:
      - entity: switch.family_chores_general_laundry_room
        name: Laundry Room
      - entity: switch.family_chores_general_kitchen
        name: Kitchen
      - entity: switch.family_chores_general_dining_room
        name: Dining Room
      - entity: switch.family_chores_general_living_room
        name: Living Room
      - type: divider
      - entity: switch.family_chores_general_library
        name: Library
      - entity: switch.family_chores_general_entry
        name: Entry
      - entity: switch.family_chores_general_upstairs_hall
        name: Upstairs Hall
      - type: divider
      - entity: switch.family_chores_general_playroom
        name: Playroom
      - entity: switch.family_chores_general_basement_hall
        name: Basement Hall
      - type: divider
      - entity: switch.family_chores_general_upstairs_bathroom
        name: Upstairs Bathroom
      - entity: switch.family_chores_general_small_bathroom
        name: Small Bathroom
      - entity: switch.family_chores_general_basement_bathroom
        name: Basement Bathroom
```

### Parent strip (optional)

```yaml
type: entities
title: Chores Tonight
entities:
  - sensor.family_chores_status
  - switch.family_chores_approved_today
  - time.family_chores_payout_time
  - button.family_chores_send_approval_now
  - button.family_chores_pay_now
```

## Privacy

Everything stays on your Home Assistant. The only messages that leave it are the notifications to your own phones, sent through the Companion app.
