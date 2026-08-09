# Campus Food Delivery Platform — Project Context

## Background

At Constructor University Bremen, students currently order food from 5–6 local restaurants through
informal WhatsApp group chats (one group per restaurant). Uber Eats, Wolt, and Lieferando don't
reliably cover the campus, which is why this workaround exists and persists.

**Current (informal) flow:** student posts order + drop-off location + payment method (cash/card) in
the restaurant's WhatsApp group → restaurant admin replies "ok" manually → a driver calls the student
on arrival → student walks down to collect.

**Why it persists:** zero onboarding, no app install, no card requirement, a human confirms every
order. Wolt/Uber Eats don't fix this because their economics need citywide driver density — the gap
here is coverage/reliability, not UX polish.

## Vision

Build a centralized platform that beats the WhatsApp system for both students and restaurants (so
both switch voluntarily, not by force), eventually generating minimal sustainable revenue. Long-term
viability threshold: 300+ orders/day. Revenue modeling itself is deprioritized until the product is
validated — right now only a small per-order service fee is in scope (see Payment below).

## Current build scope (read this carefully — supersedes older/broader ideas)

**Hardware is paused.** An ESP32-based order-acceptance device (OLED + accept/refuse buttons + 58mm
thermal printer) was designed but is NOT part of the current build. Do not build device pairing,
WebSocket/MQTT device clients, or print-job payloads. That work happens in a separate track later.

**Driver app is deferred.** No driver PWA, no dispatch logic yet. The state machine intentionally
stops at `out_for_delivery` for now (see State Machine below).

**Admin panel is deferred.** No restaurant/menu onboarding UI, no cross-restaurant monitor, no
analytics dashboard yet. Restaurant and menu data will be seeded directly for the MVP's known
restaurants.

**Current focus, in priority order:**
1. Student-facing app (PWA) — top priority, should feel as visually/UX polished as Uber Eats
2. Restaurant web dashboard — minimal, order-queue-as-cards interface
3. Backend: data models, order state machine, real-time channel, Stripe checkout, SMS OTP auth

## Restaurant dashboard — exact behavior

No WhatsApp integration, no physical device. A web dashboard shows a live queue of order cards.
Each card has three states:

1. **New order:** "Order #XXXX" + item list + `[Accept]` `[Refuse]` buttons
2. **After Accept:** same card updates in place to item list + `[Out for Delivery]` button
   — this triggers `placed → confirmed`
3. **After Refuse:** card updates to a reason input + auto-appended message shown back to the
   student: "Please place a new order :)" — this triggers `placed → refused`

Tapping `[Out for Delivery]` triggers `confirmed → out_for_delivery`. **Stop here for MVP** — no
`[Delivered]` button, no further transitions yet. This is a deliberate simplification of the
originally-designed 6-state machine.

## Order state machine (current MVP scope)

```
placed → confirmed → out_for_delivery   (end of current scope)
placed → refused
```

Design principles carried over from the original (hardware-oriented) design, still valid:
- One function/service is the only place status ever changes (idempotent — safe to retry)
- Every transition is logged as an audit event (actor, timestamp), not just a denormalized status
  field on the Order row

Not yet in scope but noted for later: `cancelled` (student backs out pre-confirm), `expired`
(restaurant never responds — timeout sweep), `delivered` (needs a driver flow or restaurant-side
close-out button — undecided which).

## Data models (current scope)

- **Restaurant** — name, active menus, `dashboard_token` (UUID, regenerable from Django admin —
  authenticates the restaurant dashboard's WebSocket connection; treat as a secret, never log full
  WebSocket URLs containing it)
- **MenuItem** — name, price, restaurant FK
- **Order** — student FK, **restaurant FK**, items (snapshotted name/price at order time, not live
  references — protects historical orders from later menu/price changes), drop-off point, payment
  method (cash/card — informational only, doesn't touch Stripe), status, service fee charged,
  Stripe payment reference
- **OrderItem** — snapshot of item name/price/qty at order time
- **OrderStatusEvent** — audit log of every status change (actor, timestamp) — source of truth;
  timestamp fields on Order itself are denormalized copies for cheap reads only
- **Student** — phone number (SMS OTP auth), order history
- **College** — name, mascot, `primary_color` + `secondary_color` (nullable — most colleges have
  one color, Nordmetall has two). Real values, not placeholders:
  - Nordmetall: primary `#FFD100` (yellow), secondary `#6B2C91` (purple)
  - Krupp: primary `#E63946` (red), no secondary
  - Mercator: primary `#1E63C4` (blue), no secondary
  - C3: primary `#2E8B57` (green), no secondary
- **DropPoint** — child of College, nullable block label (A/B/C or null), lat/lng. Every College
  has at least one DropPoint (single-point colleges get one implicit unlabeled row too), keeping
  `Order.drop_point` a single uniform FK regardless of whether the college has sub-blocks.

**Explicitly NOT in current scope:** `Device`, `DriverAssignment` (hardware/driver-flow models —
paused, do not build yet).

All of the above registered in Django admin as an internal ops/seeding tool (not the deferred
restaurant/menu onboarding UI — just a free internal utility, keep it going forward).

## Location picker — no Google Maps

Only 4 fixed colleges, 2 of which expand into sub-blocks. No free-text "other" address option for
MVP. No external map API/billing dependency — use a custom stylized campus illustration instead.

| College | Mascot / colors | Points |
|---|---|---|
| Nordmetall | Polar bear, yellow/purple | Single point: 53.168394, 8.654155 |
| Krupp | Phoenix, red | A: 53.167241, 8.652965 · B: 53.167193, 8.653437 · C: 53.167153, 8.653800 |
| Mercator | Cat, blue | A: 53.166976, 8.654829 · B: 53.166914, 8.655274 · C: 53.166864, 8.655748 |
| C3 | Dragon, green | Single point: 53.166206, 8.656202 |

**Picker UI:** screen splits vertically.
- Top half: stylized (non-Google) campus illustration with 4 numbered, colored pins positioned
  proportionally from the coordinates above (not literal lat/lng rendering — a normalized/relative
  layout is fine since the area is tiny and fixed). Tapping Nordmetall or C3 selects immediately.
  Tapping Krupp or Mercator reveals its 3 sub-pins (A/B/C) for a second tap.
- Bottom half: mirrored list. Nordmetall/C3 are single rows; Krupp/Mercator rows expand inline to
  show A/B/C chips.
- Selection state stays synced both directions (map tap ↔ list tap).

## Payment

Only the small service fee (€0.50–1 per order) is charged online, via Stripe (cards, Apple Pay,
Google Pay). **Food payment is unchanged** — cash or card directly to the driver/restaurant on
delivery, exactly as today. This deliberately avoids Stripe Connect, restaurant payouts, and
merchant KYC at this stage — those would be needed only if the platform ever processes the food
payment itself, which it currently doesn't.

Note: Stripe will eventually require a verified business account (tied to a German legal entity)
before real payouts — doesn't block development (Stripe test mode works fine), but flagged as a
parallel-track item before real launch.

## Auth

Students: phone number + SMS OTP. Provider not yet finalized (Twilio or Vonage are the likely
candidates) — build the OTP flow behind an interface/service so the provider is swappable without
touching calling code.

Restaurants: simple per-restaurant dashboard access (exact mechanism — token link vs.
username/password — still open; default to something minimal, no complex account system needed for
a handful of restaurants).

## Menu data

4 real restaurant menus are available and should be digitized into the MenuItem model instead of
using placeholder/lorem-ipsum data. (To be provided/pasted into the working session separately.)

## Real-time channel

WebSocket is sufficient for current scope (MQTT was originally chosen partly for the now-paused
ESP32 device — not needed while hardware is paused). Used to push new orders to the restaurant
dashboard in real time and to push order status updates to the student app.

## Tech background (for calibrating suggestions/explanations)

B.Sc. Software Development & Data Science, Constructor University Bremen. Internships at AWS
(EC2-P team, Berlin) and Deloitte Innovation Hub (Cairo). Comfortable with Django, Python,
JavaScript, Rust, Kubernetes/Docker, and embedded work (ESP32/Arduino, currently paused for this
project). Go technical — no need to over-explain fundamentals.

## Build status (update this section as work lands)

**Stack, decided and built:** Django 5 + Django Channels (Redis-backed channel layer) + Postgres
(via `psycopg` v3). Chosen over FastAPI because Channels gives WebSocket support without a separate
framework, the ORM/migrations fit the relational, audit-heavy data model well, and it matches
existing Django background. Plain `venv` + `requirements.txt` (no Poetry/uv).

**Done and verified end-to-end (real Postgres + Redis via Docker, not mocked):**
- Repo layout as described above; root `docker-compose.yml` (Postgres + Redis), root `.env`/`.env.example`
- All 8 models (Restaurant, MenuItem, Order incl. `restaurant` FK, OrderItem, OrderStatusEvent,
  Student, College with `primary_color`/`secondary_color`, DropPoint) + migrations
- College/drop-point seed command with the real coordinates and real colors from this file
- Order state machine (`transition_order_status`) — idempotent, row-locked, audit-logged; verified
  a retry produces zero duplicate events and an invalid transition is correctly rejected
- WebSocket channel: `RestaurantDashboardConsumer` (auth via `dashboard_token`) +
  `OrderStatusConsumer`; verified live — order creation pushes `order.new`, a state transition
  pushes `order.status_changed`, bad tokens are rejected
- Dashboard token: regenerable via a Django admin action on Restaurant; a `RedactTokensFilter`
  keeps it out of logs (verified against real `manage.py runserver` output); `daphne` is now
  registered in `INSTALLED_APPS` (was missing — `runserver` would've silently served HTTP-only
  with no WebSocket support without this)
- Git repo initialized (`main` branch), baseline committed
- HTTP layer (DRF + `stripe` packages), header-token auth (`Authorization: Bearer <dashboard_token>`,
  not URL-based, keeping it out of logs):
  - `POST /api/payments/create-intent/` — creates the service-fee Stripe PaymentIntent
  - `POST /api/orders/` — verifies the PaymentIntent server-side (status + amount + currency),
    rejects payment reuse (DB-unique `stripe_payment_reference`), creates the order atomically via
    `place_order()` (fixed a real bug: order+items must commit together or the WS broadcast can
    fire before items exist)
  - `GET /api/orders/<id>/` — status polling fallback
  - `GET /api/dashboard/queue/`, `POST /api/orders/<id>/{accept,refuse,out-for-delivery}/` —
    restaurant-scoped (cross-restaurant access verified to 404); refuse auto-appends "Please place
    a new order :)" per the dashboard spec above
  - Verified against real Postgres; Stripe calls currently mocked pending real test-mode API keys

**Not yet built:** student PWA, restaurant dashboard frontend, SMS OTP integration (provider not
yet chosen).

## Go-to-market (not a build task, context only)

Run in parallel with existing WhatsApp groups initially (zero risk to restaurants, strictly
additive). Recruit through the existing group chats. Onboard the busiest, most WhatsApp-fatigued
restaurant(s) first to prove volume before expanding.