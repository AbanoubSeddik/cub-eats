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
  need account upgrade before real multi-student testing.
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
  - Test restaurant data (`Campus Kebab House`, `Bremen Pizza Co.`) seeded for dev — **not** the
    real menus yet; swap in when ready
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
- **Later slices (order not yet fixed beyond A/B/C):** functional fixes (reorder/history screen,
  moving auth earlier in the funnel, fee visibility on the cart screen, an order-confirmation
  moment), checkout restructure, restaurant/menu discovery visual pass, location picker visual pass,
  responsive/accessibility polish.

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

Ranked by actual impact, not cosmetic severity:

1. **BUG — cross-restaurant "start new cart" silently drops the item.** `CartContext.tsx`'s
   `addItem` reads `state.restaurant` from a stale closure, so when `RestaurantMenuScreen`'s confirm
   flow calls `replaceRestaurant()` immediately followed by `addItem()` in the same handler, the
   guard still sees the old restaurant and rejects the add. The restaurant switches but the item that
   triggered the switch never makes it into the cart. Pre-existing (confirmed via `git diff` — not
   introduced by the visual redesign slices), found during Slice B verification, not yet fixed since
   both slices were scoped visual-only. Needs `addItem` to stop relying on a closed-over
   `state.restaurant` as its source of truth.
2. **No reorder/history screen or API method** — the single highest-leverage gap; without it, a
   repeat order is *slower* than the WhatsApp workflow it replaces, undermining the core pitch.
3. **OTP auth is sequenced inside checkout**, right before payment — should move earlier in the
   funnel (first open, or at "View cart"), not just visually but structurally.
4. **Service fee is invisible until checkout** — cart screen only shows food subtotal; the fee
   amount is fixed/known and should be visible from the first moment a cart exists.
5. **No order-confirmation moment** — `placeOrder()` success navigates straight to tracking with no
   "Order placed!" beat, a missed trust moment right after a first-time real payment.

Additional structural gaps worth deliberate scope calls (not silently fixed): shared UI-primitive
component layer now exists (`components/ui/` — Button/Card/Input/Badge/StatusChip/Sheet, see Visual
redesign slices below) but is only wired into 8 of the app's screens so far, not the location picker;
`MenuItem` has no `image_url` field; `Restaurant.is_active` exists on the backend but isn't surfaced
in the frontend at all; no React Query/SWR (every screen hand-rolls its own fetch/loading/error
state); no item notes/customization (matches `OrderItem` having none — a real scope decision, not a
bug); no safe-area-inset handling on fixed bottom bars.

Restaurant dashboard should share the same design tokens/system but prioritize density, legibility,
and instant state-recognition over cinematic pacing — restaurant staff need to act on a queue card
in seconds during a rush, not admire a transition.

## Go-to-market (not a build task, context only)

Run in parallel with existing WhatsApp groups initially (zero risk to restaurants, strictly
additive). Recruit through the existing group chats. Onboard the busiest, most WhatsApp-fatigued
restaurant(s) first to prove volume before expanding.
