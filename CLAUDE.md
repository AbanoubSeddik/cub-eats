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

```d2
placed → confirmed → out_for_delivery   (end of current scope)
placed → refused
placed → cancelled   (student backs out pre-confirm — done, see Build status)
placed → expired     (restaurant never responds — done, see Build status)
```

Design principles carried over from the original (hardware-oriented) design, still valid:

- One function/service is the only place status ever changes (idempotent — safe to retry)
- Every transition is logged as an audit event (actor, timestamp), not just a denormalized status
  field on the Order row

Not yet in scope: `delivered` (needs a driver flow or restaurant-side close-out button — undecided
which).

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

## Location picker — real map via Leaflet + OpenStreetMap (not Google Maps)

Only the fixed colleges below, each with 1 or more drop points. No free-text "other" address option
for MVP. Uses **Leaflet.js + OpenStreetMap tiles** — no API key, no billing account required (unlike
Google Maps). If usage ever scales well beyond campus, OSM's own tile servers ask for reasonable
request volume; swapping to a dedicated free-tier tile provider (MapTiler, Stadia Maps) at that
point is a one-line tile-URL config change, not a rewrite.

| College | Mascot / colors | Points |
| --- | --- | --- |
| Nordmetall | Polar bear, yellow/purple | Single point: 53.168394, 8.654155 |
| Krupp | Phoenix, red | A: 53.167241, 8.652965 · B: 53.167193, 8.653437 · C: 53.167153, 8.653800 · E: 53.168039, 8.652761 · F: 53.168170, 8.651534 (no "D", intentional) |
| Mercator | Cat, blue | A: 53.166976, 8.654829 · B: 53.166914, 8.655274 · C: 53.166864, 8.655748 |
| C3 | Dragon, green | Single point: 53.166206, 8.656202 |

**Picker UI:** screen splits vertically.

- Top half: a real Leaflet map centered on campus, with 4 college markers (colored per
  `College.primary_color`/`secondary_color`) plotted at their real lat/lng — no custom proportional
  placement math needed, Leaflet handles real positioning/pan/zoom natively. Tapping Nordmetall or
  C3 selects immediately. Tapping Krupp or Mercator reveals its sub-block markers on the map for a
  second tap.
- Bottom half: mirrored list. Nordmetall/C3 are single rows; Krupp/Mercator rows expand inline to
  show their block chips (Krupp: A/B/C/E/F, Mercator: A/B/C).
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

Students: phone number + SMS OTP via **Twilio Verify** (decided and built — see Build status below).
Vonage was the other candidate; Twilio Verify won as the purpose-built product (handles code
generation/expiry/rate-limiting) rather than raw SMS. Built behind `apps/students/otp_client.py` so
the provider stays swappable without touching calling code.

Restaurants: simple per-restaurant dashboard access via **token link** (decided and built) —
`Restaurant.dashboard_token`, used as the WebSocket URL token and as an `Authorization: Bearer`
header for HTTP endpoints. No account system.

## Menu data

4 real restaurant menus are available and should be digitized into the MenuItem model instead of
using placeholder/lorem-ipsum data. (To be provided/pasted into the working session separately.)

Dev/test data is a separate concern from the above — see `seed_dev_restaurants` in Build status
below for the standard way to (re)populate 5 believable-but-fake restaurants for local development
and screen verification, distinct from the eventual real menu digitization.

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
  - `POST /api/payments/create-intent/` — creates the service-fee Stripe PaymentIntent; verified
    against the real Stripe test API (not mocked) — real PaymentIntent, confirmed with a Stripe
    test card token, verified server-side. Uses `allow_redirects: never` (no return_url needed —
    all of card/Apple Pay/Google Pay are non-redirect payment methods)
  - `POST /api/orders/` — verifies the PaymentIntent server-side (status + amount + currency),
    rejects payment reuse (DB-unique `stripe_payment_reference`), creates the order atomically via
    `place_order()` (fixed a real bug: order+items must commit together or the WS broadcast can
    fire before items exist)
  - `GET /api/orders/<id>/` — status polling fallback
  - `GET /api/dashboard/queue/`, `POST /api/orders/<id>/{accept,refuse,out-for-delivery}/` —
    restaurant-scoped (cross-restaurant access verified to 404); refuse auto-appends "Please place
    a new order :)" per the dashboard spec above
  - `GET /api/colleges/` (nested drop points), `GET /api/restaurants/`,
    `GET /api/restaurants/<id>/menu/` — public read endpoints for the student app. CORS configured
    for the frontend dev origin.
- **SMS OTP auth (Twilio Verify)** — not raw SMS, the purpose-built Verify product (handles code
  generation/expiry/rate-limiting). `apps/students/otp_client.py` wraps it;
  `POST /api/auth/request-otp/` + `POST /api/auth/verify-otp/` issue a `StudentSession` bearer
  token on success. `POST /api/orders/` now requires this token (`request.user` resolved to the
  authenticated `Student`) instead of trusting a client-supplied phone number — the raw-phone stub
  is gone. Needs `TWILIO_ACCOUNT_SID`/`TWILIO_AUTH_TOKEN`/`TWILIO_VERIFY_SERVICE_SID` in `.env`;
  verified end-to-end against the *real* Twilio API with placeholder creds (got the expected 404
  from Twilio, proving the full chain works — will just succeed once real creds are dropped in).
  Twilio trial accounts can only send to manually-verified numbers — fine for solo testing, will
  need account upgrade before real multi-student testing. **Confirmed blocker as of testing:**
  Twilio requires paid account credit before it will actually send OTP SMS (401 "no requested
  permission" on trial with insufficient/no funds) — this is a real, non-code blocker; needs the
  Twilio account topped up before end-to-end OTP can be tested with real SMS delivery. Parallel
  track item, same category as the Stripe business-verification note above — doesn't block further
  development, blocks real testing/launch.
- **Student PWA** (`frontend/student-app/`): Vite + React + TypeScript + Tailwind v4, installable
  (manifest + service worker generated in production build). Verified live in-browser:
  - Location picker uses a **real Leaflet + OpenStreetMap map** (see Location picker section above)
    — no API key/billing. `flyToBounds` needs `map.invalidateSize()` + a `requestAnimationFrame`
    defer on first mount, or it throws `Invalid LatLng (NaN, NaN)` because the CSS aspect-ratio
    container hasn't laid out yet when Leaflet initializes — already handled in `CampusMap.tsx`.
  - Menu browsing, cart (quantity steppers, sticky cart bar), checkout: OTP login step (replaces
    the old raw phone field) → cash/card choice → Stripe Payment Element for the service fee →
    order placement, all gated on having a valid session token
  - Stripe Payment Element renders live from the real test account; the client-side
    `stripe.confirmPayment()` call itself is the one link not verified by automation (Stripe's
    PCI-isolated iframe blocks browser-automation click-through by design) — do a manual test
    click-through (test card `4242 4242 4242 4242`) to close this loop if not already done
  - Test restaurant data seeded for dev — **not** the real menus yet; swap in when ready. Originally
    just `Campus Kebab House`/`Bremen Pizza Co.` (manually added); a proper `seed_dev_restaurants`
    management command now covers all 5 — see Build status below.
- **Restaurant dashboard** (`frontend/restaurant-dashboard/`, port 5174): order-queue-as-cards per
  the dashboard spec above (New → Accept/Refuse, Confirmed → Out for Delivery, Refuse reveals a
  reason field). Login via magic link (`/login/<dashboard_token>`) or pasting the token manually;
  `GET /api/dashboard/me/` (new — resolves token → restaurant name) validates it before entering
  the queue. Verified live end-to-end: initial queue fetch, WebSocket push of new orders with zero
  manual refresh, accept/refuse/out-for-delivery all confirmed against the real DB and audit log.
- **Found and fixed a real infra bug while wiring the dashboard's WebSocket**: `channels-redis`
  4.3.0 has no upper bound on `redis`, so pip installed `redis` 8.x by default — its async client
  isn't validated against channels-redis's blocking receive loop and threw spurious
  `redis.exceptions.TimeoutError` on every WebSocket connection (silently stuck on "Connecting…").
  Pinned `redis<6` in `requirements.txt`. Separately, `.env`/`.env.example`/`settings.py` defaults
  now use `127.0.0.1` instead of `localhost` for `DATABASE_URL`/`REDIS_URL` — Docker Desktop on
  macOS doesn't reliably bind published ports on `::1`, which "localhost" can resolve to first.

- **Visual redesign Slice A — design foundations** (`frontend/student-app/src/components/ui/`,
  `src/dev/DesignSystemDemo.tsx` at `/design-system`, `src/index.css`): self-hosted Inter variable
  font (`@fontsource-variable/inter`, not a CDN link — the PWA's existing service worker can cache
  it, no runtime dependency on a third-party font host); a real typographic scale as Tailwind
  `@utility` classes (`text-display`/`title`/`body`/`label`/`price`/`status`, tabular-nums baked
  into Display and Price); all 8 official color tokens added as CSS variables *alongside* (not
  replacing) the pre-existing `--color-brand`, since deleting it immediately would have unstyled
  every screen before they were retrofitted; an 8px-based spacing scale (`--spacing-xs` through
  `--spacing-page`) additive to Tailwind's own scale, so no existing screen's spacing shifted;
  shared primitives `Button` (primary/secondary), `Card` (real shadow elevation, not border-only),
  `Input`, `Badge`/`StatusChip` (parametrized by the 4 real order states, with a color-darkening
  formula so Shiny Yellow stays legible as text on its own tint), and `Sheet` (real bottom sheet,
  slide-up + drag handle). Verified live in an isolated `/design-system` route with zero changes to
  any real screen.
- **Visual redesign Slice B — retrofit** (`Layout`, `RestaurantsScreen`, `RestaurantMenuScreen`,
  `CartScreen`, `CheckoutScreen`, `OtpLogin`, `PaymentStep`, `OrderStatusScreen`): every one of those
  swapped onto the Slice A primitives — visual/component change only, zero logic changes. Extended
  `Button` with a `size` prop and `Card`/`Input` with a `className` passthrough once real usage
  needed them (both backward-compatible, discovered while actually wiring the components in).
  `OrderStatusScreen`'s 3-circle stepper keeps its exact existing *structure* (the route-fill
  redesign is still a separate later slice) but is now recolored per real state (green =
  passed/confirmed/out_for_delivery, yellow = current-and-placed, muted Navy = future), plus a
  `StatusChip` next to the order number. `RestaurantMenuScreen`'s ad hoc "start new cart?" modal now
  uses the real `Sheet`. `--color-brand` fully removed from `index.css` (grep-verified zero
  remaining references) now that nothing needs it. One color-usage judgment call made explicit:
  "Mobility Blue reserved for the primary CTA per screen" was read as *the one* screen-advancing
  action — e.g. `RestaurantMenuScreen`'s sticky "View cart" bar — so per-row "Add" buttons are Navy-
  outline secondary, not blue; flagged to the user as a real design decision, not a mechanical
  default, in case per-row Add was meant to stay blue. Verified live end-to-end including a real
  `placed → confirmed` transition pushed over the actual WebSocket with the stepper/StatusChip
  updating color live, no refresh.
  **Found, not fixed (pre-existing, predates both slices):** `CartContext.tsx`'s `addItem` reads
  `state.restaurant` from a stale closure. When `RestaurantMenuScreen`'s cross-restaurant "start new
  cart" flow calls `replaceRestaurant()` immediately followed by `addItem()` in the same handler,
  the guard still sees the *old* restaurant (React hasn't re-rendered yet) and silently rejects the
  add. Net effect: confirming "start new cart" switches the restaurant but drops the very item that
  triggered the switch — cart ends up empty. `git diff` confirmed zero changes to that file from
  either slice, so this bug has been live since the cart was first built, not introduced by the
  redesign. Needs a real fix (e.g. `addItem` taking the target restaurant id as its source of truth
  instead of reading `state` from closure) — left alone since both slices were scoped visual-only.

- **Slice C (done): tracking redesign + imagery strategy + fly-to-cart.**
  - **Tracking screen** (`RouteProgress.tsx`, `OutForDeliveryBanner.tsx`, rewritten
    `OrderStatusScreen.tsx`): replaced the 3-circle stepper with a route-fill (2 segments, 3
    waypoints — Placed/Confirmed/Out for delivery). Pure-CSS `scaleX(0)→scaleX(1)` transform per
    segment — animates only on a real state change (CSS transitions don't fire on first paint), so
    no extra JS orchestration needed. `out_for_delivery` triggers a full-width Healthy Green banner
    with personalized copy pulling the real drop point (e.g. "Head to Krupp — Block A now"), plus a
    service-worker notification if the tab is hidden (permission requested at the `confirmed`
    transition, not on load). `refused` keeps its separate red terminal card, untouched.
  - **Restaurant/menu identity system** (no real photos exist yet — AI/stock images explicitly
    rejected as misrepresentative): added nullable `image_url` to `Restaurant` and `MenuItem`
    (migrated), wired into all serializers/types. New `lib/identity.ts` derives a deterministic
    hue/gradient from the restaurant name; `RestaurantAvatar.tsx` renders the real photo if
    `image_url` is set, else the gradient-tinted identity treatment. Menu screen hero header is now
    Display-scale typography over the same accent. Menu item thumbnail slot renders only when a
    real `image_url` is present — no placeholder box (avoids reading as a broken image).
  - **Add-to-cart "short hop"** (`lib/flyToCart.ts`): a Mobility Blue dot animates from the tapped
    button to the cart icon (360ms) on both the Add button and the quantity-stepper "+".
  - All three signature interactions from the Design System section are now built and verified live
    (route-fill via real WebSocket transitions, banner, fly-to-cart via DOM inspection).
  - Verified: `tsc -b` + `npm run build` clean, no regressions to cart/checkout/OTP (untouched
    files). The pre-existing `CartContext` stale-closure bug remains unfixed, still out of scope.
  - Not yet committed — do this in the next session.

**Bug-fixing pass (post-Slice-C):** Slice C committed as `064a9e4`. Then:

- **Fixed — CartContext stale-closure bug** (the one documented above): `addItem` now reads from a
  `stateRef` updated synchronously on every write (`commit()`), instead of a closed-over `state`
  value — fixes the root cause for any future chained cart calls, not just this one call site.
  Verified live: cross-restaurant switch now correctly lands the triggering item.
- **Fixed — Leaflet `Invalid LatLng (NaN, NaN)`** (`CampusMap.tsx`), reproducible on every location-
  picker load (~8 uncaught errors/load) — a single `requestAnimationFrame` wasn't always enough for
  the CSS aspect-ratio container to lay out. Replaced with a poll-until-sized loop (capped at 30
  frames).
- **Fixed — no WebSocket reconnect** (`OrderStatusScreen.tsx`) — a dropped connection silently
  stalled tracking forever. Added reconnect with capped exponential backoff, an order re-fetch on
  every reconnect (catches up on any status change missed while disconnected), and a minimal
  "Reconnecting to live updates…" indicator. Verified by killing the backend mid-session and
  confirming auto-recovery + catch-up.
- **Fixed — TypeScript `strict` mode was never enabled** (`tsconfig.app.json`) — enabled it, zero
  new errors surfaced, kept as a free safety win.
- **Fixed — Stripe `create_service_fee_intent()` had no error handling** (`stripe_client.py`),
  unlike every other external-API call site in the codebase — a Stripe outage/bad key raised an
  unhandled `StripeError` → raw 500. Now returns a graceful 502 JSON error, matching the existing
  Twilio-failure pattern.
- **Fixed — malformed dashboard/student tokens crashed with a raw 500** (WebSocket consumer +
  both HTTP authentication classes) — a token matching the URL regex's shape but not valid UUID
  grouping raised an uncaught `ValidationError`. **Security-relevant**: this leaked a full Django
  debug traceback to the client. Most reachable via the dashboard's manual-token-paste login. All
  three sites now return the same clean 403/close(4004) used for "token not found." Verified live
  with valid tokens still working.
- **Audited, no bug found**: `AuthContext`/`LocationContext` (neither has the stale-closure
  bug's two preconditions), React key warnings (none), `any` usage (none), Twilio OTP failure
  handling (already solid), malformed-request validation on order endpoints (solid), the state
  machine itself (no gaps).
- **Explicitly not touched** (per scope): reorder/history, auth placement in checkout, cart fee
  visibility, location picker's visual styling (the NaN fix above is a bug fix, not a visual pass).
- Not yet committed as of this report — commit before the next slice.

**Not yet built:** driver flow (deferred per CLAUDE.md scope). Location picker screen
(`LocationPickerScreen.tsx`/`CampusMap.tsx`) has not been touched by any redesign slice yet — still
on its original ad hoc styling.

## Visual redesign — slice plan

Following the repository audit + creative-direction pass (see Design system section above), the
redesign is split into bounded slices rather than one uncontrolled task:

- **Slice A (done): design foundations** — typography (Inter, self-hosted), color tokens, shared UI
  primitives (Button/Card/Input/Badge/StatusChip/Sheet), spacing scale. Purely additive, reviewable
  in isolation at `/design-system`; landed with zero changes to any existing screen.
- **Slice B (done): retrofit** — swapped the 8 pre-existing screens/components (Layout, Restaurants,
  RestaurantMenu, Cart, Checkout, OtpLogin, PaymentStep, OrderStatus) onto the Slice A primitives.
  Visual/component swap only, no logic changes — see Build status below for exact details, including
  a pre-existing cart bug found (not introduced) during verification.
- **Slice C (done): tracking redesign + imagery strategy.** Route-fill status progression +
  out_for_delivery high-attention takeover on OrderStatusScreen; add-to-cart "short hop" on
  RestaurantMenuScreen; a non-photographic (deliberately, since no real restaurant photos exist yet
  — AI/stock images were explicitly rejected as misrepresentative) typographic/color identity system
  for restaurants and menu items, plus a nullable `image_url` field added to `Restaurant` and
  `MenuItem` so real photos can be dropped in later without a redesign. All three signature
  interactions are now live. See Build status for full details.
- **Not yet touched:** the location picker screen (`LocationPickerScreen.tsx`/`CampusMap.tsx`) is
  still on its original ad hoc styling — deliberately out of scope for A/B/C so far.
- **Slice D (done): location picker visual pass.** Last student-app screen retrofitted onto the
  design system — `LocationPickerScreen.tsx` now uses `Card` elevation for the map container and
  college rows, `text-title`/`text-body` typography, and the real `Badge` component for the
  "Selected" pill (was hand-rolled, untouched by A/B — verified this by checking, not assuming).
  College colors correctly stay quarantined here (Badge tints with the college's own
  `primary_color`, not Healthy Green). `CampusMap.tsx` needed zero changes — markers already used
  college-quarantined colors correctly. Zero functional/logic changes; map pan/zoom/select/expand
  verified identical. Committed `b1c8f79`.
- **Slice E (done): restaurant dashboard visual pass.** Ported the full design system (typography,
  color tokens, spacing, `Card`/`Badge`/`Input`/`StatusChip`, self-hosted Inter) to
  `frontend/restaurant-dashboard/` — a separate Vite app untouched until now. `Button` ported with
  an added `danger` variant (Diversity Red) for Refuse. Tuned for density per the existing
  dashboard-tempo note: tighter grid gap, solid-filled (not outline) Accept/Refuse at full size for
  instant glanceability, StatusChip colors now actually follow the real semantic rule (previous ad
  hoc badge had `confirmed` as blue and `refused` as grey — neither matched the yellow/green/red
  rule). Two real bugs introduced by the port, caught and fixed before committing: (1) `text-title`
  (22px) card heading collided with the status chip and wrapped at the real ~320px card width in
  the 3-column grid — dropped to `text-lg`; (2) `max-w-sm` silently resolved to 16px instead of
  Tailwind's 24rem default, because the ported theme's custom `--spacing-sm: 1rem` shares the same
  theme namespace Tailwind's `max-w-*` scale reads from — fixed with `max-w-[24rem]` (arbitrary
  value bypasses the collision); confirmed the student app has no instance of this same collision.
  No dashboard logic touched (WebSocket, the three action endpoints, token auth). Verified live
  end-to-end: magic-link login, bad-token error, a live WS-pushed new order, Accept→Confirmed→Out
  for Delivery, and Refuse-with-reason (DB-audit-confirmed the exact composed message). Committed
  `daf5a46`.
- **Slice F (done): checkout restructure — closes all 3 ranked functional gaps at once.**
  - 3 visible steps in `CheckoutScreen.tsx`: (1) confirm drop-off — compact college-colored chip,
    editable inline via a new `Sheet`-based `DropOffPicker` (deliberately not sharing a component
    with `LocationPickerScreen` to avoid touching that already-verified Slice D); (2) payment method
    (unchanged logic); (3) service fee — Stripe `PaymentIntent` now auto-starts on arrival at this
    step. New `StepProgress` component: a single filling line (Mobility Blue), not dots, per the
    route-fill motif. Horizontal `translateX` slide between steps.
  - **Gap 1 closed** — OTP auth moved out of checkout entirely, now shown inline on `CartScreen` in
    place of the Checkout button when unauthenticated ("Logged in as X · Log out" once
    authenticated); `CheckoutScreen` redirects to `/cart` if reached unauthenticated.
  - **Gap 2 closed** — service fee now visible on `CartScreen` from the moment a cart exists, via a
    new `GET /api/payments/config/` endpoint that exposes the fee without creating a throwaway
    Stripe `PaymentIntent` just to read it.
  - **Gap 3 closed** — new `OrderConfirmedScreen` (`/orders/:id/confirmed`): order number in Display
    type, "Sent to {restaurant}," auto-advances into tracking after 1.5s or one tap; a direct visit
    with no router state steps straight through to tracking instead of showing an empty confirmation
    (verified live).
  - **Real bug found and fixed**: Step 3 wedged permanently on "Starting payment…" — a React
    StrictMode double-effect interaction where the guard checked `loading` alongside `checkout`, so
    the first (StrictMode-simulated) effect instance's abandoned `setLoading(true)` blocked the
    second, surviving instance from ever firing its real request. Fixed by dropping `loading` from
    the guard/dependency array. Verified fixed across a fresh reload and repeat run-through.
  - Verified live through Stripe Element rendering (Card/MB WAY/Satispay) at step 3; the actual
    `stripe.confirmPayment()` click-through remains the one link automation can't verify (Stripe's
    PCI-isolated iframe, documented since the original Stripe integration) — **do another manual
    click-through**, since the checkout flow changed structurally since the last one.
  - Committed `fe2572d`, isolated cleanly from the still-uncommitted bug-fixing-pass changes despite
    both touching `orders/views.py`/`orders/urls.py`.

**Bug-fixing pass — committed as `b01a874`** (CartContext fix, WebSocket reconnect, CampusMap NaN
fix, TS strict mode, 3 backend error-handling fixes incl. the security-relevant malformed-token
crash). Working tree is now fully clean — every prior slice (A through F) and this pass are all
committed.

## Design system — "The Short Walk"

**Concept.** Everything in this product is structurally about short, known distances between fixed
points — four colleges, a dozen-odd drop points, a handful of restaurants, all within a few hundred
meters (this is *why* the product exists — Wolt/Uber Eats need citywide density, this campus is
small enough that a person can just walk it). So the UI reads as a system of fixed points and short,
legible routes between them, mirroring the real Leaflet map already at the core of the app. An order
isn't an abstract state machine; it's a short walk from a kitchen to a named spot a student stands
near every day. Status progression is a route filling in, not steps ticking off. Mobility Blue is
reserved specifically for motion/routes (live tracking, the map, "in transit") — never static chrome
— so when it appears, it means something is actually moving. This supersedes any earlier generic
"Apple x Awwwards" reference brief; it's grounded in this product specifically, not adapted from
unrelated references.

**Typography (decided and built, see Visual redesign Slice A below).** Single variable grotesk:
Inter, self-hosted. Defined scale: Display (order number, confirmation), Title (screen headers),
Body, Label (small, uppercase, tracked), Price (tabular-nums, distinct weight), Status (small, bold,
semantic-colored). Order numbers and prices carry `font-variant-numeric: tabular-nums`.

**Color usage rules** (tokens per the section below):

- Navy `#00204D` — dominant base: primary text, headers
- Mobility Blue `#00B2FF` — reserved for the primary CTA per screen and anything genuinely "in
  motion" (map elements, live-tracking accents, WS-connection indicator). Must NOT appear on
  generic links, static badges, or hover states.
- Healthy Green `#00D19E` — `confirmed`/`out_for_delivery` only
- Diversity Red `#EB1700` — `refused` + destructive actions only
- Shiny Yellow `#FFC700` — `placed`/pending only
- Graphene `#141414` / Light Grey `#F9F9F9` / White — text-on-light, app background, card surfaces
- College colors stay quarantined to the location-picker/map/drop-off-badge context only — never
  app-wide. Known collision risk: Mercator's blue (`#1E63C4`) is close to Mobility Blue; a Mercator
  marker and a "your order is moving" accent must stay visually distinguishable.

**Layout.** Single-column mobile grid, 8px base spacing unit, 16-20px content margin, consistent
section rhythm between stacked cards.

**Shape language** (varied by role, not "everything is a rounded card"; decided and built, see
Visual redesign Slices A/B below — currently live on 8 of the app's screens, not yet the location
picker): full-pill buttons; restaurant/menu cards get real elevation (shadow), not border-only;
inputs get a smaller radius than buttons; modals become real bottom sheets with a drag handle and
slide-up transition; status chips (pill, small, semantic-colored) built as `StatusChip`; menu rows
flatten to hairline dividers once a list is long, to avoid card fatigue (not yet done — still
individual cards everywhere a list appears).

**Motion.** Quick and low-ceremony (150-220ms, ease-out) — deliberately not cinematic, since long
transitions fight the "faster than WhatsApp" mandate. Status changes animate as a route/line filling
in, not a circle popping. Add-to-cart gives a brief (300-400ms) "item moves toward the cart icon"
micro-interaction instead of a static toast. `out_for_delivery` gets real visual weight (larger,
full-width banner) since it's the one moment a student needs to physically act — plus a system
notification via the existing service worker if the tab isn't focused.

**Three signature interactions:**

1. Route-fill status progression on the tracking screen (low cost — CSS/SVG stroke-dashoffset)
2. Add-to-cart "short hop" — item visually moves toward the cart icon (low-moderate cost)
3. `out_for_delivery` high-attention takeover — full-width banner + system notification (moderate
   cost — needs a sensibly-timed notification-permission prompt, not requested on first load)

**Deliberately NOT borrowed from Apple/Awwwards-style references:** no cinematic splash/hero
moments or long staggered entrances; no scroll-jacking/parallax/scroll-triggered reveals; no
onboarding carousel (zero-onboarding is the whole pitch); no artificially-paced loading choreography
(today's plain "Loading…" is honest and fast — must not regress); no hidden-affordance
gestures (this audience is mixed-literacy, occasional users — every primary action stays
tap-visible); no glassmorphism/heavy blur (must run smoothly on a mid-range Android on dorm wifi);
no hover-driven patterns (100% mobile flow); no celebratory animation on every micro-success (one
earned confirmation beat after payment, not confetti on every add-to-cart). Governing constraint:
**must stay faster and clearer than posting in a WhatsApp group** — craft level is borrowed from the
references, pacing and behavior are not.

## Known frontend gaps (from the repository audit — address alongside or before visual redesign)

**All ranked functional gaps are now CLOSED.** Kept here for the historical record:

1. ~~BUG — cross-restaurant "start new cart" silently drops the item~~ — **FIXED**, bug-fixing pass.
2. ~~No reorder/history screen or API method~~ — **CLOSED**. New `GET /api/orders/mine/` +
   `HistoryScreen`/`/history` route, reachable via a header icon. Reorder cross-references the
   *current* live menu (skips items no longer available) and shows a Sheet-based confirmation —
   with an explicit warning when it would replace a different restaurant's items already in the
   cart — before repopulating the cart. Verified live: same-restaurant reorder, cross-restaurant
   reorder-with-replace-warning, correct quantities landing in cart.
3. ~~OTP auth is sequenced inside checkout~~ — **CLOSED (Slice F)**.
4. ~~Service fee is invisible until checkout~~ — **CLOSED (Slice F)**.
5. ~~No order-confirmation moment~~ — **CLOSED (Slice F)**.

**New gap identified during end-to-end testing, now CLOSED: student phone number on the restaurant
dashboard.** Added a new `OrderDashboardSerializer` (dashboard-only — deliberately kept separate
from the public student-polling `OrderDetailView`, so phone numbers can never leak via a guessable
order ID on the public endpoint) wired into the queue, all three action responses
(accept/refuse/out-for-delivery), and the live WebSocket `order.new` push. Renders as a tap-to-call
link on each dashboard order card. Verified both via REST and the real-time push, and confirmed it
persists correctly through the Accept response.

**Login confirmed by design, not a gap:** phone number + Twilio Verify OTP is the entire student
auth system — no separate account/password, the `StudentSession` token from a successful verify is
the only auth token in play.

**Dark mode — done, committed `997f810`.** System-preference by default (media query on first
load, via an anti-FOUC inline script in `index.html` applying the class before first paint), manual
toggle (sun/moon icon in `Layout`'s header) overrides and persists via `localStorage`, stays
live-synced to OS changes until the user picks one explicitly. Class-based `dark:` variant
(`@custom-variant dark`), not a pure media query, specifically so the manual override is possible.
Because almost every screen already consumed colors as CSS variables (not literal hex), redefining
the neutral tokens under `.dark` re-themed most of the app with **zero component changes** — direct
payoff of the Slice A token architecture. Semantic status colors, Mobility Blue, and college colors
are explicitly unchanged in dark mode, per spec.
What actually needed fixing (things not expressed as tokens): 2 solid-fill Navy usages (cart badge,
selected payment chip) needed a new fixed `--color-navy-solid` since flipping Navy under them
would've made them illegible; `Layout`'s icon links had no explicit text color at all (invisible on
a dark header); restaurant-identity gradients faded to literal `white` (dark-aware
`restaurantAccent()` variant + new `--color-surface` token fixed it); **Stripe's Payment Element
needed an explicit `appearance.theme: 'night'/'stripe'` config** since it doesn't auto-inherit page
theme — `key={theme}` added so a mid-checkout toggle properly re-themes an already-mounted Element;
2 `hover:bg-light-grey` spots that were really hover-surface effects (would've matched the dark
background exactly) fixed to `hover:bg-navy/5`; 2 arbitrary navy-tinted shadows got explicit `dark:`
variants. Verified live across every screen in both directions (system default + manual override +
persistence), including the real Stripe Element in dark mode and a full real order lifecycle with
all semantic colors (StatusChip, route-fill, refused red, out-for-delivery banner) confirmed
legible and correct. `tsc` and production build clean.

**Refund handling on refusal — done, committed `98e9950`.** `Order.refund_status`
(not_applicable/pending/succeeded/failed) + `stripe_refund_reference`, migrated.
`stripe_client.refund_service_fee()` issues a full refund via `stripe.Refund.create()`, same
error-wrapping pattern as the existing Stripe calls. `transition_order_status()` restructured so
the atomic DB transition (status + `refund_status=PENDING`) commits first and independently — the
actual Stripe refund attempt only happens *after* that commit, so a Stripe outage can never block
or undo the refusal itself; the restaurant's refuse action always succeeds. Result updates
`refund_status` to `SUCCEEDED`/`FAILED` and pushes a second WebSocket update. Failures are logged at
`ERROR` with full traceback (not swallowed) and are a filterable `refund_status` column in Django
admin, so a failed auto-refund is findable for manual follow-up. Student app's refused tracking
screen shows the refund outcome (distinct honest copy per state) alongside the decline message,
driven by both initial fetch and live WS push. Verified live and not mocked: a real Stripe test
PaymentIntent refunded and independently confirmed via Stripe's own API (`refunded: true`), the
live WS-driven path, and a simulated Stripe outage during refund (refusal still succeeded,
`refund_status` correctly `failed`, nothing crashed).

**Housekeeping:** a `token.txt` in the repo root (two dashboard tokens, untracked) should be added
to `.gitignore` explicitly rather than left merely untracked — defense-in-depth against an
accidental broad `git add .` later.

## Pre-pilot gaps identified during real-world review (post feature-complete)

With every original functional gap closed, a review of what a real pilot would expose surfaced
further items:

- ~~Restaurant open/closed status~~ — **done**, see Build status below.
- ~~Refund handling on refusal~~ — **done**, see Build status below.
- ~~Order timeout/expiry~~ — **done**, see Build status below (`expired` state, background sweep).
- ~~Order cancellation before restaurant response~~ — **done**, see Build status below.
- ~~Basic abuse/fraud guardrails~~ — **done**, see Build status below (OTP + order-placement rate
  limiting, cancellation/refusal visibility in admin).
- ~~Referral mechanic~~ — **done**, see Build status below (referral code, first-paid-order-triggered
  service-fee credit, new minimal profile screen). Note the one flagged, deliberately-not-built gap
  inside it: a credit spent on an order that's later cancelled/refused/expired isn't restored.
- **Not code — GDPR privacy policy.** Real phone numbers + payments from real EU students requires
  one before pilot launch, not after.
- **Deliberately deprioritized for pilot scale:** restaurant self-service menu-item availability
  toggling (Django admin is an acceptable manual workaround for 4-6 restaurants).

Additional structural gaps worth deliberate scope calls (not silently fixed): shared UI-primitive
component layer now exists (`components/ui/` — Button/Card/Input/Badge/StatusChip/Sheet, see Visual
redesign slices below); ~~`MenuItem` has no `image_url` field~~ — **done**, see the imagery policy
section below; ~~`Restaurant.is_active` exists on the backend but isn't surfaced in the frontend at
all~~ — **done**, see the open/closed status work in Build status below; no React Query/SWR (every
screen hand-rolls its own fetch/loading/error state); ~~no item notes/customization~~ — **done**,
see Build status below; no safe-area-inset handling on fixed bottom bars.

Restaurant dashboard should share the same design tokens/system but prioritize density, legibility,
and instant state-recognition over cinematic pacing — restaurant staff need to act on a queue card
in seconds during a rush, not admire a transition.

## Imagery policy — REVERSED (read this if referencing the earlier no-fake-photos decision)

**The original Slice C decision — no AI-generated or stock photography, since it misrepresents
restaurants that don't have real photos — has been deliberately reversed by the founder.** Current
policy: AI-generated images AND Google-sourced images are both approved for use as restaurant/menu
imagery, used as general appetite-appeal/category photography (not claimed to be the literal exact
dish from that specific restaurant).

**Flagged explicitly and knowingly accepted, not overlooked:** Google-sourced images carry a real
copyright infringement risk — they are someone else's copyrighted work (photographer, blogger,
another restaurant), and using them in a commercial app is infringement regardless of scale. This
was raised clearly before the decision was made; the founder chose to accept this risk. If revisited
later, the technical swap-out is simple (see the image upload mechanism below) — the business/legal
exposure during the time they're in use is the actual risk, not a technical one.

`Restaurant.image_url`/`MenuItem.image_url` were upgraded from plain URL/text fields to real Django
`ImageField`s with file upload support in Django admin — changing an image is now "choose file,
save" in admin, no external hosting/URL-hunting needed. Falls back to the existing typographic/
gradient identity system when no image is set (some restaurants/items may still lack one).

**Done, committed:**

- **Real image upload** (`9fba065`) — `Restaurant`/`MenuItem` gained a real Django `ImageField`
  alongside the legacy `image_url` text field, with an admin thumbnail preview. Serializers resolve
  in order: real upload → legacy URL → null. Zero frontend changes needed (already built to consume
  a plain URL). Verified live for all three resolution cases with real files.
- **Swipe gestures** (`58ea1a6`) — swipe-right-to-add on menu rows, swipe-left-to-remove on cart
  lines, built with plain Pointer Events (no new dependency added). Both existing tap controls
  (Add button, quantity stepper) still work unchanged — additive, not a replacement, per the
  original accessibility concern. Verified live via simulated drag gestures on both screens.
- **Photo-led visual pass** (`d28e134`) — image-forward restaurant cards with a taller hero for
  real photos, hairline dividers in checkout's order summary. Deliberately did NOT add a fabricated
  delivery-ETA (nothing in the data model grounds a real one, and a fake number would contradict the
  project's own anti-artificial-signal stance) and deliberately did NOT touch the Navy/Mobility Blue
  color system, judging that real photography delivers "brighter" on its own.
- Minor housekeeping left for later: `RestaurantAvatar.tsx` and `lib/identity.ts` still carry stale
  docstring references to the old "no AI/stock photos" policy — harmless, worth a cleanup pass next
  time either file is touched for something else.

**Pre-confirmation order exits: cancellation + auto-expiry — done.** Both `cancelled` (student
backs out) and `expired` (restaurant never responded) added to `OrderStatus`, only reachable from
`placed` — once a restaurant has acted, neither applies. Both reuse the exact refund mechanism
built for `refused` (`REFUNDABLE_TERMINAL_STATUSES` in services.py generalizes the old
refused-only check to all three) — same atomic-commit-then-refund-after pattern, a Stripe outage
during a cancel/expire can never block the transition itself.

- `POST /api/orders/<id>/cancel/` — student-scoped (404 for another student's order, not 403, same
  reasoning as the dashboard's cross-restaurant scoping), 409 if the restaurant has already
  responded. Tracking screen shows "Cancel order" only while `placed`, behind a `Sheet` confirm
  that states the refund up front.
- **Auto-expiry sweep — the project's first background task system, deliberately NOT Celery +
  Celery Beat.** The actual workload is one idempotent periodic query ("find placed orders older
  than `ORDER_EXPIRY_MINUTES` — 8, configurable — expire each") — Celery + Beat would mean two new
  long-lived processes, a new dependency, and its own operational surface for a job with no
  fan-out and nothing long-running, exactly the kind of infrastructure this project has
  consistently deferred elsewhere (Stripe Connect, driver dispatch, a bespoke admin panel). Instead:
  a daemon thread (`apps/orders/scheduler.py`) started from `OrdersConfig.ready()`, guarded against
  both the runserver autoreloader's watcher/child split and every non-server `manage.py` invocation
  (migrate, seed commands, tests, ...) — zero new infrastructure, works inside the existing
  `manage.py runserver` process with no docker-compose changes. The same underlying
  `expire_stale_orders()` function is also exposed as a standalone management command, for manual
  testing now and as the cron/CronJob entry point a real deployment running Daphne directly
  (bypassing `manage.py runserver`, where the thread's start guard doesn't fire) would call instead
  — flagged as a known gap for that deployment shape, not silently assumed away.
- Dashboard: `QueueScreen`'s WS handler now removes a card on *any* terminal status
  (refused/cancelled/expired) instead of just relabeling it in place — this also fixes a pre-existing
  gap where a second staff tab never removed a refused card on its own (only the tab that actually
  clicked Refuse did, via its local REST response). Cancel/expire have no such local action to
  piggyback on — the restaurant never does anything — so this WS-driven removal is the only way
  either ever disappears live.
- Tracking screen: `expired` gets distinct copy from `refused` — "The restaurant didn't respond in
  time — nobody declined your order," not framed as a decision, since nobody made one.
- Verified live end-to-end, both real (not mocked): a real order cancelled via the UI, refunded
  (independently confirmed via Stripe's own Refund API), dashboard card disappearing over WS with
  zero manual refresh; a second order left alone with `ORDER_EXPIRY_MINUTES=1` /
  `ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS=10` temporarily set, auto-expired by the background thread on
  its own (no management command run manually) ~60s later, both apps updating live over WS.

**Per-item order customization (notes) — done.** `OrderItem.notes` (nullable `TextField`, e.g. "no
onions") flows: cart → checkout → `place_order()` → dashboard card → tracking screen → order
history → reorder.

- **Placement decision, flagged rather than guessed:** the note affordance lives in the cart, not on
  `RestaurantMenuScreen`'s menu row. The spec's one hard requirement was that the existing one-tap
  Add (button + swipe-to-add) stay exactly as fast, with nothing new in that path — putting the
  affordance on the menu row would have meant either a second, slower add path or an extra
  interstitial before the tap-add completes. The cart already exists continuously from add to order
  placement and the spec calls notes "editable up until checkout," which maps naturally onto "the
  cart is where you manage line items," not "a decision made once at add-time." `CartContext.addItem`
  gained an optional `notes` parameter that only applies when a call creates a brand-new line — every
  existing call site (tap Add, swipe-to-add) keeps calling it exactly as before, so the fast path's
  behavior is provably unchanged, not just visually unchanged.
- Cart UI: collapsed `+ Add a note` link by default, expands an inline textarea only on request;
  becomes `"note text" · Edit` once set. No separate save step blocks checkout — the note is just
  cart-line state like quantity.
- Dashboard: notes get a bold, tinted callout under the item (not a muted footnote) so kitchen staff
  catch "no onions" in a glance during a rush — deliberately not a semantic status color (Shiny
  Yellow/Healthy Green/Diversity Red are reserved, see color rules above), a neutral Navy-tinted chip
  instead, so it reads as "important" without borrowing meaning from placed/confirmed/refused.
- **Reorder decision, flagged rather than guessed:** notes carry over on reorder (the recommended
  default) — a repeat "no onions" is far more likely wanted again than not, and silently dropping it
  would be the more surprising outcome for something this small. Shown in the reorder preview Sheet
  before confirming, same as everywhere else notes appear.
- Verified live end-to-end, real (not mocked) Stripe payment: added an item via the fast tap-Add path
  (confirmed unchanged), added a note from the cart, confirmed it in the checkout review, placed a
  real order, confirmed the dashboard's prominent callout, confirmed it persisted to order history,
  confirmed reorder carried it back into a fresh cart with an Edit affordance still available.

**Dev restaurant seed data — done.** `seed_dev_restaurants` (`apps/restaurants/management/commands/`)
is now the standard way to reset/repopulate dev restaurant data — not a one-off script. 3 new
restaurants (Wok This Way, Green Bowl Co., Bella Burger) on top of the existing Campus Kebab House/
Bremen Pizza Co., each with 12-14 menu items across mains/sides/drinks — real enough to actually
exercise existing UI paths rather than just adding volume:

- Green Bowl Co. defaults `is_active=False` — closed, alongside 4 open restaurants, so the list's
  open/closed mix is genuinely visible together, not tested in isolation.
- Images deliberately vary per-combination, not just per-restaurant: Wok This Way has a restaurant
  photo *and* 2 item photos; Green Bowl Co. has a restaurant photo (closed + photo, not just closed +
  gradient) but no item photos; Bella Burger has no restaurant photo (gradient-identity fallback) but
  2 item photos anyway — "restaurant has no photo but some items do" is its own real combination, not
  reducible to "restaurant has a photo" or "nobody does."
- Placeholder images are generated locally with Pillow (deterministic solid color, hashed from the
  name) rather than fetched from a network image host — this is throwaway dev data, not a real
  place, so it doesn't need to follow the real-restaurant imagery policy above, but it does need to
  work offline and be reproducible on any machine that runs the command.
- 3 items across the new restaurants are `is_available=False`, re-exercising the existing
  unavailable-items-filtered-from-public-menu behavior with real volume instead of just 1-2 items.
- Prices deliberately span both single- and double-digit euro amounts within the *same* menu (e.g.
  Wok This Way: €2.00 to €12.50), not clustered — a real test of the price column's tabular-nums
  alignment.
- Idempotent: `Restaurant`/`MenuItem` rows use `update_or_create` keyed on name (restaurant+name for
  items), and an already-attached image is never regenerated or re-attached on a re-run — verified by
  running it twice and confirming identical row counts (5 restaurants, 44 items) and exactly 6 image
  files on disk, no duplicates.
- Verified live: the 5-restaurant list shows the full open/closed × photo/no-photo matrix together;
  swiped 5 items onto the cart from Wok This Way's 12-item menu across rows with and without
  thumbnails, all clean; the resulting 5-line checkout review visibly exercises the hairline-divider
  treatment (CLAUDE.md's shape-language goal) with real price-width variation; confirmed via the raw
  API that all 3 unavailable items are absent from their restaurant's public menu response.

**Basic abuse/fraud guardrails — done.** Real students are coming; this was a real gap, not a
theoretical one.

- **New `CACHES` setting** (`django.core.cache.backends.redis.RedisCache`, Django's built-in
  backend — no new dependency) backs DRF's throttle state. Points at a separate Redis DB index
  (`CACHE_URL`, `/1`) from `CHANNEL_LAYERS`'s `/0`, so cache keys and Channels' own keys can never
  collide on the same Redis instance.
- **OTP request throttle** (`apps/students/throttling.py`, `PhoneNumberOtpThrottle`) — a custom
  `SimpleRateThrottle` keyed on the phone number in the request body, not IP/user (there's no
  session yet at request-otp time, and IP-keying would let campus-wifi neighbors block each other).
  3/hour, on top of whatever rate-limiting Twilio Verify already does internally — this protects a
  specific student's phone from repeated SMS, Twilio's own limit protects Twilio's send volume.
  DRF's default `Throttled` exception already renders "Request was throttled. Expected available in
  N seconds." — no custom error handling needed for the "try again in X" requirement.
- **Order placement throttle** (`apps/orders/throttling.py`, `OrderPlacementThrottle`) — DRF's
  stock `UserRateThrottle` (per the instruction to use DRF's built-in throttling rather than
  hand-rolling it), subclassed only to set a custom scope, 10/hour. `Student` isn't built on
  `AbstractBaseUser` (no password/username — auth is purely OTP-issued session tokens), so it
  didn't have `.is_authenticated`, which `UserRateThrottle.get_cache_key` needs to decide whether
  to key on the user's pk vs. the request's IP — added `is_authenticated = True` as a class
  attribute rather than subclassing/overriding the throttle itself, so the stock DRF class works
  completely unmodified.
- **Cancellation/refusal visibility** — two new derived (not stored) Django admin columns on
  `Student`: a live `.count()` per row, not a scoring system, so a pattern like "cancelling
  repeatedly after payment" is noticeable to a human reviewing the changelist, not auto-acted-on.
  **Judgment call, flagged rather than silent:** kept as two separate columns (Cancelled, Refused)
  instead of one merged number — a restaurant refusing an order is a different signal from a
  student cancelling one, and merging them would make the exact pattern this exists to surface
  *harder* to read.
- **Explicitly not built, per scope:** device fingerprinting, IP-based blocking, automated account
  suspension — flagged as future considerations if warranted, not built now. False positives on a
  handful of real users would be worse than the abuse itself at this scale.
- Verified live against the real Twilio/Stripe APIs, not mocked: 4 rapid request-otp calls for the
  same number — the first 3 reached Twilio, the 4th correctly throttled with the clear "try again"
  message. 10 real orders (real confirmed Stripe PaymentIntents) placed back-to-back for one student
  all succeeded — confirming the rate doesn't interfere with normal fast reordering — and the 11th
  within the same hour was correctly throttled. Admin column logic verified directly (no superuser
  exists in this environment to check the rendered changelist): a student with 2 cancelled + 1
  refused order showed exactly that, an unrelated student showed 0/0.

**"Order my usual" home-screen shortcut — done.** A prominent card at the top of `RestaurantsScreen`
(the post-login home screen), hidden entirely for a student with no order history yet.

- **Reused, not duplicated, per the instruction:** the reorder mechanism (live-menu cross-reference,
  cross-restaurant-replace warning, cart populate) was extracted out of `OrderHistoryScreen` into a
  shared `useReorder()` hook (`hooks/useReorder.ts`) + `ReorderPreviewSheet` component, generalized
  to take a flat `{restaurantId, items}` target instead of a full historical order — the same
  mechanism now drives both history's per-order Reorder button and this new single-item shortcut,
  with zero logic duplicated between them. `OrderHistoryScreen` itself has zero behavior change,
  confirmed by re-verifying its existing reorder flow after the extraction.
- **"Usual" definition, a real judgment call:** the menu item appearing across the most *distinct
  orders* — not the highest summed quantity. Frequency here is meant to capture a repeat habit
  ("you keep coming back to this"), not bulk-buying in a single order (3× fries once shouldn't
  outrank 1× doner ordered on three separate visits). `lib/usual.ts`'s `computeUsual()`.
- Falls back to the most recent resolvable item (distinct "Order again" copy, not "Your usual") when
  nothing has actually repeated across separate orders yet — including the simple one-order case,
  per the explicit instruction not to call a single data point a "usual".
- **Quantity/notes default, flagged rather than guessed:** the shortcut always adds 1 of the item
  with no carried-over note, even if a past order had a note or a different quantity — this is a
  fresh "one of my usual" shortcut, not a replay of one specific past order (replaying an exact past
  order, notes and quantity included, is what history's own Reorder button is already for).
- Card uses Mobility Blue — read as *the* primary CTA of this screen (the single fastest path to
  ordering for a returning student), matching the color rule's existing precedent (e.g. checkout's
  "Continue"), not a generic static badge. Disabled with "Closed right now" copy, not hidden, when
  the usual's restaurant is currently closed — same non-hiding precedent as the restaurant list's
  own Closed badge.
- Verified live with 3 real students (real Stripe-paid orders): a repeat-pattern student (Chicken
  Doner ordered in 2 of 3 orders, one different item in between) correctly showed "Your usual:
  Chicken Doner from Campus Kebab House" and tapping through the Sheet landed it in the cart exactly
  like history's reorder does; a single-order student showed "Order again" with the correct distinct
  copy; a zero-history student showed no card at all.

**Referral mechanic — done.** Each `Student` gets a short (6-char, uppercase+digits,
`generate_referral_code()`) unique referral code, auto-generated on creation. A new minimal account
screen (`ProfileScreen.tsx`, `/profile`, reachable via a new header icon in `Layout` alongside the
existing history icon — the frontend had no account/profile screen before this) shows the student's
own code with a share action and current credit balance.

- **UX-flow decision, flagged rather than guessed:** a referral code can only be applied at signup —
  specifically, only on the first `VerifyOtpView` call for a phone number that creates a brand-new
  `Student` row (`get_or_create`'s `created=True`). Phone+OTP is the entire auth system with no other
  natural "signup moment," so this was the only sensible place to hang it; applying it on every login
  wasn't an option since there's no separate account-creation step to attach the field to. `OtpLogin`
  surfaces this as a collapsed "+ Have a referral code?" link that expands into an optional field —
  never a blocking step. An invalid/self-referral code doesn't fail the login; `VerifyOtpView` still
  creates the account and returns `referral_applied`/`referral_error`, and the frontend holds the
  result back with a "Continue" button so the error is actually seen, not silently swallowed.
- **Reward is a countable credit, not a cash balance or refund** — `Student.free_service_fee_credits`
  (`PositiveIntegerField`), consumed one at a time at checkout. This matches the spec's own framing
  ("free service fee on next paid order," not money back).
- **Trigger is the referee's first successfully paid order, not signup** — `apps/students/services.py`'s
  `apply_referral_code()` only creates a `Referral` row (referrer/referee link, `reward_granted=False`)
  at signup; the actual reward (+1 credit to both sides, via `F()` expressions to avoid a
  read-modify-write race granting two different students' credits) is granted by
  `apps/orders/services._maybe_grant_referral_reward()`, called from inside `place_order()`'s atomic
  transaction, gated on `Order.objects.filter(student=student).count() == 1` (i.e. this is genuinely
  the referee's first-ever order) — a signed-up-but-never-ordered referee grants nothing, closing the
  free-signup-abuse gap the spec called out.
- **Self-referral guard**: `apply_referral_code()` rejects a code matching the referee's own phone
  number before creating the `Referral` row.
- **Credit consumption is server-decided, never client-supplied** — `PlaceOrderView` computes
  `use_credit = request.user.free_service_fee_credits > 0` itself and branches: with a credit, skips
  Stripe entirely (`payment_intent_id`/`service_fee_amount` become `None`/`0`) since Stripe can't
  create a zero-amount `PaymentIntent`; without one, the existing Stripe-verification path is
  unchanged. `place_order()`'s new `consume_credit` flag row-locks the `Student` (`select_for_update`)
  and decrements atomically inside the same transaction as order creation, raising
  `NoCreditAvailableError` (409) if a race already spent it — same "never trust the client" pattern
  already established for Stripe payment verification.
- **`PaymentConfigView` changed from `AllowAny` to authenticated** (it now needs to know per-student
  credit state to answer honestly) and gained `credit_available`/`amount_due` — used by both
  `CartScreen` (fee line: struck-through original price + bold "FREE" once a credit exists, "Service
  fee (credit applied)" label — visible before checkout starts, not a checkout-only surprise) and
  `CheckoutScreen` (skips the Stripe step's PaymentIntent creation entirely when `credit_available`,
  rendering a direct "Place order" button instead — no Stripe Elements ever mounted in that branch).
- **Deliberately not built: credit refund on cancellation.** If a credit-covered order is later
  cancelled/refused/expired, the spent credit is not currently restored — only a paid Stripe fee gets
  refunded (see the existing refund-on-refusal mechanism above). Flagged as a known gap, not a silent
  omission; low real-world stakes at pilot scale (a lost free-fee credit, not lost money) but worth
  fixing before a real launch if credit-covered cancellations turn out to be common.
- **Real bug found and fixed during this feature's own live verification, not specific to
  referrals:** `CheckoutScreen.placeOrder()` cleared the cart and then called `navigate()` to the
  order-confirmed screen — but clearing the cart made the screen's own pre-existing "redirect to
  /restaurants once the cart is empty" effect fire before the intended navigation reliably won the
  race, so placing an order could silently bounce past both `OrderConfirmedScreen` and the tracking
  screen straight back to the restaurant list (confirmed live: zero `GET /api/orders/<id>/` request
  ever fired). This is a general `placeOrder()` bug, not introduced by or unique to the credit path —
  it could affect a normal Stripe-paid order too. Fixed with a ref flag (`orderPlacedRef`) set right
  before the cart is cleared, checked by the redirect effect so it no-ops during the
  order-just-placed transition. Verified fixed: a fresh credit-covered order now correctly lands on
  the tracking screen.
- Verified live end-to-end with real (not mocked) test students, since Twilio's trial-account limit
  (already documented above) blocks sending real OTP SMS in this environment: `apply_referral_code()`
  exercised directly against the real dev DB (self-referral rejected, invalid code rejected, valid
  code creates a `Referral` row), then real HTTP calls (real Stripe PaymentIntents, real order
  placement) using directly-created `StudentSession` tokens for everything downstream of OTP — the
  referee's first paid order granted +1 credit to both referrer and referee; each one's next order
  correctly consumed exactly one credit (`service_fee_amount` became `0.00`, no
  `stripe_payment_reference`); a student with no credit and no `payment_intent_id` was correctly
  rejected (400). Browser-verified: `ProfileScreen` renders the code/share button/credit count
  correctly (the share button's `navigator.share`/clipboard-fallback paths are both blocked by this
  sandbox's browser-automation restrictions — analogous to the project's already-documented Stripe
  PCI-iframe click-through limitation, not a defect); `CartScreen`'s credit-adjusted fee display; and
  the full `CheckoutScreen` credit-covered flow through to a real order landing on the tracking
  screen, post-navigation-bug-fix. All test data (3 students, their sessions, the `Referral` row, and
  5 test orders) cleaned up after verification.

## Mobile app packaging — student app goes native, restaurant dashboard stays web

**Decision (revisits an earlier scope choice — read this before assuming PWA-only anymore):** the
original decision was "PWA to start, avoiding app-store friction," explicitly reasoned as matching
the WhatsApp system's zero-onboarding advantage. That reasoning was reconsidered deliberately, not
forgotten — the founder wants the **student-facing app to be a real downloadable app** (App
Store/Play Store), specifically to support native features like push notifications done properly
and, eventually, iOS Live Activities (lock-screen live status). **The restaurant dashboard stays
exactly as it is** — a browser-based web app, no packaging needed; restaurant staff already have a
device with a browser open, no benefit to a native wrap there.

**Approach: Capacitor**, not a rewrite. Capacitor wraps the existing `frontend/student-app/`
React/Vite codebase in a native shell — effectively 100% code reuse, every screen and the entire
design system carries over unchanged. What's added on top: Xcode/Android Studio for builds, an
Apple Developer account ($99/yr) and Google Play account ($25 one-time) for real store distribution,
app review processes on both stores, and native push notifications (APNs/FCM) replacing the current
web-push implementation — genuinely more reliable than web push, no iOS Safari PWA-install quirk.

**Live Activities (iOS lock-screen live status) is explicitly NOT included in the base Capacitor
wrap** — it needs custom native Swift code (a custom Capacitor plugin, not a standard one), and is
being treated as a separate, later scope item once the base native app is working, not bundled into
this work.

**Staged plan:**

- **Stage 1 — DONE (iOS verified live, Android blocked on local tooling).** Capacitor packages
  (`@capacitor/core`/`cli`/`ios`/`android`) added to `frontend/student-app/`. App identity: name
  **"CUB Eats"**, bundle ID `com.cubeats.student` — **placeholder**, chosen since no real registered
  domain/company exists yet; reconsider before any real store submission. `capacitor.config.ts`:
  `webDir: 'dist'` (matches Vite's existing output, no Vite config changes needed). This Capacitor
  version uses **Swift Package Manager** for iOS plugins, not CocoaPods — no `Podfile`/CocoaPods
  install actually needed, contrary to earlier expectation. `VITE_API_BASE_URL`/`VITE_WS_BASE_URL`
  were already env-configurable from earlier tunnel-testing work; documented per-target values in
  `.env.example` (iOS Simulator: `localhost` as-is; Android Emulator: `10.0.2.2`; real device: LAN
  IP or tunnel). Backend: `DJANGO_ALLOWED_HOSTS` default now includes `10.0.2.2`,
  `CORS_ALLOWED_ORIGINS` default now includes `capacitor://localhost` (iOS) and `http://localhost`
  (Android's default scheme).
  **iOS: live-verified, not just built.** Booted an iPhone 17 simulator, built via `xcodebuild`
  against the generated `App.xcodeproj`, installed and launched via `simctl`. Real app renders
  inside the native shell: live Leaflet/OSM map with real college markers, real data fetched from
  the actual Django backend over plain HTTP, full design system (typography, dark mode, cards)
  intact. Zero functional changes, as intended for a scaffolding stage.
  **Found, not fixed (out of scope for this stage): no safe-area-inset-top padding on the fixed
  header** — it renders partly under the status bar/Dynamic Island. Never surfaced in browser/PWA
  testing since the browser/home-screen chrome already handled it; only visible now that the app
  owns the full native screen. Almost certainly affects every screen, not just the one checked.
  Needs `padding-top: env(safe-area-inset-top)` — worth fixing soon, it's a first-impression issue
  on a real device.
  **Android: not verified.** No Android SDK/`adb`/JDK on this machine. Platform added and
  configured identically to iOS, but unbuildable until Android Studio is installed locally.
  Not committed as of this report — commit before starting anything else.
- **Stage 2 (after Stage 1, blocked on external account setup): native push notifications.**
  Requires a Firebase project (FCM, for Android + as the common layer) and an Apple Developer
  account with APNs configured (for iOS) — parallel-track external setup, same category as the
  earlier Twilio/Stripe account requirements, not something Claude Code can do standalone.
- **Stage 3 (later, separate scope): Live Activities.** Custom native plugin work, not started yet.

**Also still open, unchanged by this decision:** the tunnel-based real-phone testing (Cloudflare
Tunnel/ngrok) requested earlier remains the right way to test on real devices *before* any of this
Capacitor work, and is a useful sanity check even after it's built.

## Go-to-market (not a build task, context only)

Run in parallel with existing WhatsApp groups initially (zero risk to restaurants, strictly
additive). Recruit through the existing group chats. Onboard the busiest, most WhatsApp-fatigued
restaurant(s) first to prove volume before expanding.
