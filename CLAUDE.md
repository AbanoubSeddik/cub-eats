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

**Driver app is deferred — partially un-deferred.** Stage 1 (backend foundation) is DONE — see
"Driver flow" below: a `Driver` model, order assignment/batch-dispatch, the driver-authenticated
mark-delivered endpoint, and the state machine's `out_for_delivery -> delivered` transition are all
real and built. What's still deferred: any actual driver-facing app/UI (drivers currently have no
screen of their own — Stage 1 is backend-only, deliberately, so its endpoints exist for a driver
frontend to call in a later stage), and the restaurant dashboard's drag-and-drop assign/dispatch UI
(the Manage tab has no driver section yet — Stage 1 built the API it will call).

**Admin panel is deferred — partially un-deferred.** Founder-facing cross-restaurant monitoring/
analytics is still deferred, and restaurant *onboarding* (creating a new Restaurant row, issuing its
dashboard_token) still happens via Django admin, not self-service. But a restaurant managing its
*own* existing data — its menu items, its open/closed status, its rush-hour alerts — is now
self-service via the dashboard's Manage tab (see Restaurant dashboard section below). This was a
deliberate, scoped un-deferral: the founder-facing piece of the original admin panel idea stays
paused, only the single-restaurant-manages-itself slice shipped.

**Current focus, in priority order:**

1. Student-facing app (PWA) — top priority, should feel as visually/UX polished as Uber Eats
2. Restaurant web dashboard — minimal, order-queue-as-cards interface
3. Backend: data models, order state machine, real-time channel, Stripe checkout, SMS OTP auth

## Restaurant dashboard — exact behavior

No WhatsApp integration, no physical device. A web dashboard, two tabs: **Queue** and **Manage**.

**Queue tab** shows a live queue of order cards. Each card has three states:

1. **New order:** "Order #XXXX" + item list + `[Accept]` `[Refuse]` buttons
2. **After Accept:** same card updates in place to item list + `[Out for Delivery]` button
   — this triggers `placed → confirmed`
3. **After Refuse:** card updates to a reason input + auto-appended message shown back to the
   student: "Please place a new order :)" — this triggers `placed → refused`

Tapping `[Out for Delivery]` triggers `confirmed → out_for_delivery`. **Stop here for MVP** — no
`[Delivered]` button, no further transitions yet. This is a deliberate simplification of the
originally-designed 6-state machine.

**Manage tab — DONE.** Restaurant self-service, deliberately scoped to the restaurant's *own*
existing data (see Current build scope above — the founder-facing cross-restaurant admin panel
stays deferred; this un-defers only that one slice).

- Full CRUD on the restaurant's own menu items: add (name, price, optional image upload reusing the
  existing `ImageField` mechanism — see Imagery policy section), edit, remove, and toggle
  availability (`MenuItem.is_available`) per item. Genuinely new — no self-service item management
  existed anywhere before this; Django admin had been the only way.
- The open/closed toggle and the rush-hour alert trigger both relocated here from Queue's header —
  identical behavior, just moved. Rush-hour alert now renders as an always-visible section (not a
  click-to-reveal panel behind a header button) now that it has a dedicated page to live on;
  `RushHourAlertPanel`'s `onClose` prop became optional to support this without touching its actual
  send/throttle logic.
- Deals/Offers (Stage 2 of the Rush hour alerts + Deals/Offers priority) now lives here too,
  right alongside rush-hour alert — see "Rush hour alerts + Deals/Offers" below for full detail.
- Backend: `DashboardMenuItemsView` (GET all of the restaurant's own items — including unavailable
  ones, unlike the public menu endpoint which filters to available-only; POST creates) and
  `DashboardMenuItemDetailView` (PATCH partial-update, DELETE) in `apps/restaurants/`, scoped to
  `request.user` (the authenticated Restaurant) with the same 404-not-403 cross-restaurant
  protection pattern as the existing dashboard order-action views. Deleting a menu item is safe for
  order history since `OrderItem.menu_item` is already `on_delete=SET_NULL` — a past order's
  name/price/qty was snapshotted at order time, never a live reference.
- **Real bug found and fixed during live verification, not theoretical**: DRF's base
  `Field.get_value()` treats multipart/form-encoded payloads (the only way to attach an image) as
  HTML-form input, and for a *non-partial* serializer, a boolean field absent from that payload is
  read as an unchecked checkbox and silently defaults to `False` — not "not provided." This meant
  creating a menu item with a photo (multipart, by necessity) landed as unavailable with zero
  indication why, even though `MenuItem.is_available` defaults to `True`. PATCH is unaffected since
  it's always `partial=True`, which DRF explicitly exempts from this behavior — only reproduced on
  CREATE. Fixed by defaulting `is_available` to `True` in the request data before validation in
  `DashboardMenuItemsView.post()`, while still letting an explicit value in the payload override it
  either way. Verified all three cases directly against the running server: multipart create with no
  `is_available` (→ `True`, the fix), JSON create with no `is_available` (→ `True`, was already
  correct), and multipart create with an explicit `is_available=false` (→ `False`, still respected).
- Frontend: `DashboardLayout` (new shared header — restaurant name, Queue/Manage tab nav, log out)
  wraps both screens; `QueueScreen` trimmed to just its own content (the WS "Live" status dot moved
  from the shared header into Queue's own content, since it's Queue-specific state a shared layout
  has no business owning). New `Switch` UI primitive extracts the pre-existing open/closed toggle's
  pill visual (healthy-green/navy-20, not Mobility Blue — a routine on/off flip, not a destructive
  action or a CTA) into a reusable component, used for both the relocated open/closed toggle context
  and the new per-item availability toggles. `api.ts`'s shared `request()` helper now skips the
  default JSON `Content-Type` header when the body is `FormData`, so the browser can set its own
  multipart boundary — the one change needed to support image upload at all; every existing JSON
  call site is unaffected.
- **Verified live, fully end-to-end, nothing mocked**: added a real menu item (name, price, no
  image, since this sandbox's file-picker automation can't attach a real file — the multipart bug
  above was instead verified directly against the API), edited its name/price, toggled it
  unavailable and confirmed via the real `GET /api/restaurants/13/menu/` public endpoint that it
  disappeared from the actual student-facing menu, then removed it entirely. Separately drove a real
  order through placed→confirmed via the Queue tab (WS-pushed live, Accept clicked) to confirm the
  tab restructure didn't touch Queue's own functionality. Toggled open/closed and sent a real
  rush-hour alert from their new Manage-tab location, both confirmed against the real API responses.

## Order state machine (current MVP scope)

```
placed → confirmed → out_for_delivery → delivered   (delivered: driver-authenticated mark-delivered)
placed → refused
placed → cancelled   (student backs out pre-confirm)
placed → expired     (restaurant never responds — timeout sweep)
```

All four terminal-from-`placed` exits (`refused`/`cancelled`/`expired`, plus the earlier-built
refund-on-terminal-exit mechanism) and the driver flow's `out_for_delivery → delivered` step are
DONE — this section had gone stale relative to Build status/Pre-pilot sections below for some time;
corrected here rather than left as a "not yet in scope" note describing work finished sessions ago.

Design principles carried over from the original (hardware-oriented) design, still valid:

- One function/service is the only place status ever changes (idempotent — safe to retry)
- Every transition is logged as an audit event (actor, timestamp), not just a denormalized status
  field on the Order row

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
- **Driver** — restaurant FK, name, `token` (UUID magic-link, same pattern as
  `dashboard_token`), `is_active`. `Order.driver` is a nullable FK (`SET_NULL`) — the currently-
  assigned driver, if any; assignment doesn't itself change `Order.status` (see "Driver flow"
  below). No `DriverAssignment` join model — see that section for why a single FK was chosen
  instead of the originally-sketched join model.

(Menu item photos, `Deal`, and the referral/notification/session fields added to `Student` in later
sessions aren't relisted here individually — this section tracks the original core model set;
see Build status and the feature-specific sections below for everything added since.)

**Explicitly NOT in current scope:** `Device` (hardware — paused, do not build yet). A driver-facing
app/UI is also still not built (see "Driver flow" below) — only its backend.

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
further items — most now resolved:

- ~~Restaurant open/closed status~~ — **DONE.**
- ~~Refund handling on refusal~~ — **DONE.**
- **DONE — order cancellation (student-initiated) + automatic timeout/expiry, committed `f2f60fe`.**
  `cancelled`/`expired` added to the state machine, both only reachable from `placed`.
  `POST /api/orders/<id>/cancel/` (student-authenticated, own order only). Auto-expiry via a
  background daemon thread started alongside `manage.py runserver` (project's first background task
  system — deliberately not Celery+Beat, since the workload is one idempotent periodic query with no
  fan-out; the same `expire_stale_orders()` function also exists as a standalone management command
  for a future cron/CronJob deployment). **Known limitation: the thread won't start if Daphne is
  ever run directly instead of through `manage.py runserver`** — relevant whenever real hosting is
  decided. Threshold configurable via `ORDER_EXPIRY_MINUTES`/`ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS`.
  Both new terminal states reuse the refund mechanism (same atomic-commit-then-refund-after
  pattern). Frontend: tracking screen gets a "Cancel order" action (visible only while `placed`)
  behind a confirm sheet, and `expired` gets its own distinct "timed out — nobody responded" copy,
  separate from `refused`'s "declined" framing. **Bug found and fixed along the way**: the
  restaurant dashboard's WS handler only relabeled cards on a terminal status instead of removing
  them — pre-existing gap (not introduced by this slice) where a second staff tab would never clear
  a refused card on its own; now removes on any terminal status. Verified live, both genuinely
  end-to-end: a real cancel with an independently-Stripe-confirmed refund and live dashboard
  removal, and a real automatic expiry (temporarily shrunk threshold, no manual trigger) with both
  apps updating live.
- **Not code — GDPR privacy policy.** Real phone numbers + payments from real EU students requires
  one before pilot launch, not after.
- **DONE — per-item order customization, committed `4b5a74e`.** `OrderItem.notes` flows end-to-end:
  cart → checkout → order placement → dashboard → tracking → history → reorder. Note affordance
  lives in the cart (not the menu row) specifically so the existing one-tap Add and swipe-to-add
  paths stay provably unchanged — `CartContext.addItem` gained an optional `notes` param that only
  applies when creating a brand-new line, every existing call site behaves identically to before.
  Notes carry over on reorder (explicit decision: silently dropping "no onions" would be more
  surprising than preserving it). Dashboard renders notes as a bold, Navy-tinted callout — not a
  semantic status color, since yellow/green/red are reserved for order state. Verified live through
  the entire real chain with a genuinely confirmed Stripe PaymentIntent, not mocked at any step.
- **All 4 founder-prioritized items from this round are now complete:** menu item photos (mechanism
  ready), cancellation + timeout, per-item customization.
- **Deliberately deprioritized for pilot scale:** restaurant self-service menu-item availability
  toggling (Django admin is an acceptable manual workaround for 4-6 restaurants).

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
- **Stage 2 — ON HOLD (founder decision, not a technical blocker alone).** Confirmed via research:
  Apple's **free "personal team" developer accounts explicitly do not support the Push
  Notifications capability at all** — no workaround exists, this is a hard platform restriction,
  not something bypassable through Capacitor/config. Requires the paid Apple Developer Program
  ($99/yr) for iOS specifically. **Founder decision: hold off entirely on both platforms until
  ready to pay** — deliberately not doing Android-only now even though that half is free
  (Firebase/FCM needs no Apple account) and unblocked once Android Studio is installed, to avoid a
  half-native-push state. iOS continues on the existing web-push implementation (real, functional
  today, with the known iOS Safari PWA-install/16.4+ quirk) until this is revisited. The $99/yr is
  not avoidable long-term for real iOS push or Live Activities — this defers *when* it's paid, not
  *whether*.
- **Stage 3 — blocked on Stage 2, which is on hold.** Live Activities has no free-tier path at all,
  since it needs the Push Notifications entitlement as a prerequisite regardless of implementation
  approach. Scope reminder for whenever this resumes: needs a Widget Extension target added
  directly in Xcode (ActivityKit + WidgetKit, native Swift — not addable through Capacitor config
  alone), a custom Capacitor plugin to start/update/end the activity from React code, and
  backend support for Apple's Live-Activity-specific APNs push payload format. Treat as its own
  dedicated multi-session effort, not a quick add-on to Stage 2.

**Also still open, unchanged by this decision:** the tunnel-based real-phone testing (Cloudflare
Tunnel/ngrok) requested earlier remains the right way to test on real devices *before* any of this
Capacitor work, and is a useful sanity check even after it's built.

## Rush hour alerts + Deals/Offers (new founder priority)

**Restaurant self-service dashboard restructure — a real, deliberate un-deferral, not scope
creep — DONE, committed `d41f403`.** The dashboard gained a "Manage" tab (alongside the existing
live "Queue," which stayed untouched) housing menu item CRUD (add/edit/remove/toggle availability —
genuinely new, previously Django-admin-only), the relocated rush-hour-alert trigger, and the
relocated open/closed toggle. This is specifically the *restaurant self-service* slice of the
originally "deferred admin panel" decision — founder-facing cross-restaurant admin/analytics
remains deferred, this is scoped to a restaurant managing only their own data. Full detail in
"Restaurant dashboard — exact behavior" above. Sent as its own slice before Deals/Offers Stage 2 so
Stage 2's UI would have a home to live inside — see Stage 2 below, also now done, built into this
same Manage tab as intended.

**Bundling/combo pricing (e.g. "burger + fries + drink for €8") — confirmed addable later without
reworking the flat-discount Deal model**, they're architecturally separate (a Deal discounts
whatever's in the cart; a bundle would be its own model — a defined item set at a fixed combined
price, detected against the cart at checkout). Deliberately kept as a separate future stage rather
than folded into Stage 2, to keep that slice bounded.

**Consent question resolved: a Settings screen with granular per-category notification
preferences — DONE, committed `1269242`.** (Not a binary ship-as-is-or-gate decision.) Two
independently toggleable categories — "Order updates" (out_for_delivery) and "Restaurant offers &
alerts" (rush-hour/deals) — plus a master convenience toggle, backed by real fields on `Student`
(`order_status_notifications` default `True`, `promotional_notifications` default `False` — a
flagged opt-in choice for the promotional category specifically) and gating both push send paths
server-side, not just hiding UI client-side. Also houses the dark/light mode control (duplicated
from the existing header toggle, not replacing it). Verified live: toggling each category off
correctly suppressed that push type while the other kept working.

**Two genuinely separate features, clarified through discussion:**

1. **Rush hour alert** — restaurant-triggered, immediate, no discount. Pure push notification nudge
   ("we're quiet, order now for faster delivery"). Broadcast to all students campus-wide who've
   enabled notifications (not restaurant-specific followers, for v1).
2. **Deals/Offers** — restaurant-created, day/week-long duration, simple percentage or flat-amount
   discount **on food price** (confirmed explicitly, not the platform's service fee — this is the
   restaurant's own price, distinct from the referral-credit mechanism which discounts the service
   fee). Auto-applied at checkout during the active window, no code needed. Shown on both the
   student's order summary and the restaurant's dashboard/kitchen view, so both sides agree on what's
   actually owed at delivery (the platform never processes food payment — that stays cash/card,
   unchanged). Real menu-item bundling (combo pricing) explicitly deferred — v1 is flat %/amount
   discounts only.

**Architecture: Web Push (VAPID), NOT native push — a distinct, separate track from the paused
Capacitor Stage 2.** Free, no Apple Developer account needed (unlike native APNs), works via the
browser's own push protocol; iOS Safari has supported this since 16.4 for PWAs installed to the home
screen (same install caveat as before, but no payment gate). **Real architectural finding this
surfaced**: the existing `out_for_delivery` notification only works while the app is open somewhere
(even backgrounded) — it's a local `showNotification()` triggered by an already-open WebSocket
connection, not a true server-initiated push. A student who's fully closed the app currently gets
nothing. Building real Web Push fixes this gap too, not just enables the new features.

**Staged plan:**

- **Stage 1 — DONE, committed `aa13159`.** Web Push infrastructure (VAPID keys, `PushSubscription`
  model, a `send_push_to_students()` utility), migrated the existing `out_for_delivery` notification
  onto it (fixing the app-closed gap — it's now a true server-initiated push, not a local
  `showNotification()` off an open WebSocket), and built the rush-hour alert feature on top
  (dashboard-token-scoped, rate-limited per restaurant to prevent notification fatigue). Verified
  live against a fully-closed app on a real device.
- **Stage 2 — DONE.** Deals/Offers, built inside the Manage tab per the restructure above rather
  than a standalone panel.
  - **Backend**: `Deal` model (`apps/restaurants/models.py`) — restaurant FK, title, `discount_type`
    (percentage/flat via `DiscountType` TextChoices), `discount_value`, `starts_at`/`ends_at`, plus
    a `compute_discount(subtotal)` method (percentage-of-subtotal or flat EUR, always capped at the
    subtotal so a discount can never exceed the order itself, `Decimal.quantize()`d to cents).
    Applies to the whole order's food subtotal, not per-item — matches the flat-discount, no-
    bundling v1 scope. `Order` gained `deal` (FK, `on_delete=SET_NULL`, reference-only),
    `deal_title`, and `discount_amount` — the same snapshot/audit-trail pattern already used for
    `OrderItem`'s name/price (a third use of this pattern in the codebase now), so a deal that's
    later edited or expires never retroactively changes a past order's recorded total.
    `place_order()` looks up the restaurant's currently-active deal (`starts_at <= now <= ends_at`)
    at order-creation time and freezes the computed discount onto the order.
  - **Flagged decision — only one active deal per restaurant, enforced at creation/edit time, not
    resolved at checkout.** A restaurant can't create or update a deal whose window overlaps an
    already-active one (`DashboardDealWriteSerializer.validate()`, interval-overlap query) — rejected
    immediately with a clear error, rather than allowing overlaps and picking "the best one" at
    checkout time. Chosen because it's simpler and fully predictable on both sides: the restaurant
    gets an immediate, understandable error instead of a silently-ignored second deal, and
    `place_order()`'s active-deal lookup never needs tie-break logic since the invariant is enforced
    upstream.
  - **Public endpoint**: `GET /api/restaurants/<id>/active-deal/` — a lightweight config-style
    endpoint (mirrors `PaymentConfigView`/`PushConfigView`) so the student app can read the active
    deal without fetching the whole menu.
  - **Dashboard**: `GET/POST /api/dashboard/deals/` + `PATCH/DELETE /api/dashboard/deals/<id>/`,
    same 404-not-403 cross-restaurant scoping pattern as the existing menu-item endpoints. Create
    accepts an optional `announce: true` to push-notify students immediately, reusing
    `send_push_to_students()` and gated on `promotional_notifications` exactly like the rush-hour
    alert. **Deliberately left un-throttled** (unlike rush-hour alerts), flagged inline: a deal is
    already naturally rate-limited by the one-active-deal-at-a-time rule above, so repeated "new
    deal" spam is much higher-friction than rush-hour's single-tap nudge.
  - **Restaurant dashboard UI**: new "Deals & Offers" section in the Manage tab (`DealForm` +
    `DealRow`) — create/edit a deal (title, discount type/value, start/end via `datetime-local`
    inputs), clear current-status label ("Active until 9pm" / "Starts…" / "Ended"), optional
    "Announce via push" checkbox on create. `OrderCard` on the Queue tab now shows a discount line
    (deal title + amount) whenever an order carries one, so the kitchen sees the same total the
    student was actually charged.
  - **Student app**: active deal shown as a navy-tinted banner on `RestaurantMenuScreen` (a
    discovery signal before anything's added to cart — deliberately not also duplicated onto the
    `RestaurantsScreen` list cards, to keep the slice bounded; flagged as a placement call, not
    silently decided). `CartScreen` and `CheckoutScreen` both show the food subtotal struck through
    with the discounted total plus an explicit "{deal title} — €X off applied" line, kept visually
    separate from the service-fee line below it so the deal discount and the (unrelated) referral
    credit are never conflated. A client-side `computeDiscountCents()` (`lib/money.ts`) mirrors the
    backend's `compute_discount()` exactly for this preview — safe specifically because food payment
    is cash/card at delivery and never processed by the platform, unlike the Stripe-verified service
    fee, which never trusts a client-computed amount. `OrderStatusScreen`'s tracking view shows the
    order's own frozen `deal_title`/`discount_amount` (never recomputed live), so it stays correct
    even if the underlying deal has since changed.
  - **Verified live, end-to-end, nothing mocked**: created a real deal via the actual dashboard UI,
    placed a real order during its active window (credit-covered checkout to skip Stripe, the
    established sandbox pattern) and confirmed the exact same discount (title + €1.30 on a €6.50
    item, 20% deal) rendered identically on Cart → Checkout → the resulting tracking screen's frozen
    fields → the restaurant dashboard's live WebSocket-pushed Queue card, through Accept. Separately
    confirmed via `place_order()` directly that an order placed outside a deal's window gets
    `discount_amount = 0` and `deal_title = ""`, i.e. is correctly unaffected. All test data (order,
    student, deal) cleaned up after verification.

## Driver flow (un-defers `DriverAssignment` and the `delivered` state)

Both were explicitly out-of-scope since project start (see "Current build scope" above) — this is a
deliberate, founder-requested un-deferral, same pattern as the earlier admin-panel and driver-app
partial un-deferrals elsewhere in this file. **Stage 1 (backend foundation) — DONE.**

- **`Driver` model** (`apps/restaurants/models.py`) — restaurant FK, name, `token` (UUID magic-link,
  same pattern as `Restaurant.dashboard_token` — no account system, no OTP), `is_active`.
  **Flagged decision, not an oversight**: deliberately NOT `DriverAssignment`, the join-model
  originally sketched for this. An order can only ever be "with" one driver at a time in this v1 —
  no multi-driver handoff, no assignment history needed — so a single nullable `Order.driver` FK
  (`on_delete=SET_NULL`, same "losing the record must never corrupt order history" reasoning as
  `OrderItem.menu_item`/`Order.deal`) is sufficient and simpler. If multi-driver handoff or an
  assignment audit trail is ever needed, that's the trigger to revisit this as a real join model —
  not before.
- **State machine**: `OrderStatus` gains `DELIVERED`, only reachable from `OUT_FOR_DELIVERY` (see
  `services.ALLOWED_TRANSITIONS`) — the un-deferral of the state machine's original stop point.
  `OrderActor` gains `DRIVER` (was previously conflated with `RESTAURANT` for out_for_delivery-style
  actions) so the audit log correctly attributes a mark-delivered event to the driver who actually
  did it, not the restaurant. Same idempotent/audit-logged pattern as every other transition — a
  retried mark-delivered call is a harmless no-op, not an error.
- **Assignment is explicitly NOT a status change** — `services.assign_order_to_driver()` only sets
  `Order.driver` while `status` stays `confirmed` ("sitting in that driver's zone" per spec);
  `services.batch_dispatch()` is the one function that actually moves a driver's whole batch of
  assigned `confirmed` orders to `out_for_delivery`, wrapped in one outer transaction so the
  WS/push `on_commit` callbacks queued by each individual `transition_order_status()` call only fire
  once the whole batch has actually committed — a mid-batch failure can never leave some orders
  broadcast as dispatched while others silently weren't. `services.unassign_order_from_driver()` is
  the "drag back out of a driver's zone" case, idempotent.
- **Auth**: `DriverTokenAuthentication` (`Authorization: Bearer <driver.token>`) — same magic-link
  pattern as `DashboardTokenAuthentication`, but (unlike that one) DOES filter by `is_active`: a
  driver removed from the roster is locked out immediately, whereas a closed *restaurant* still
  needs its own dashboard to reopen itself. `IsAuthenticatedDriver` mirrors `IsDashboardRestaurant`.
- **Endpoints** — restaurant-scoped (`DashboardTokenAuthentication`, same 404-not-403
  cross-restaurant pattern as menu items/deals): `GET/POST /api/dashboard/drivers/` +
  `PATCH/DELETE /api/dashboard/drivers/<id>/` (roster CRUD — this is what the Manage tab's driver
  section will call once its UI lands in a later stage, built now per the spec: "build the API now
  even though the UI comes later"), `POST /api/orders/<id>/assign/` (body `{driver_id}`),
  `POST /api/orders/<id>/unassign/`, `POST /api/dashboard/drivers/<id>/dispatch/` (batch). Driver-
  scoped (`DriverTokenAuthentication`, own token not the restaurant's): `GET /api/driver/orders/`
  (their own current `out_for_delivery` orders), `POST /api/driver/orders/<id>/delivered/`.
- **`OrderDashboardSerializer`** gains `driver_id`/`driver_name` (`SerializerMethodField` for the
  name, not a dotted `source=` — that raises `AttributeError` serializing an unassigned order
  instead of just returning null).
- **Realtime**: a new `notify_assignment_changed()` pushes assignment/unassignment changes to the
  restaurant's dashboard group only (multi-staff-tab sync) — deliberately NOT also to the student's
  order group, since assignment doesn't change `status` and a student doesn't need to know which
  driver an order is sitting with pre-dispatch. `delivered` transitions need no new realtime code —
  they flow through the existing generic `notify_status_changed()` unchanged, reaching both the
  restaurant dashboard and the student's tracking screen automatically.
- **Real bug found and fixed, not theoretical, surfaced by this stage's own backend change**: the
  restaurant dashboard's `QueueScreen` receives every `order.status_changed` WS push for its
  restaurant regardless of target status (not just the ones it currently cares about), and its
  `StatusChip`/`STATUS_CONFIG` is a `Record` keyed by every known status — a `delivered` push
  arriving for a card still visibly sitting in the Queue tab (from the pre-existing "no removal on
  `out_for_delivery`" relabel-in-place behavior) would have looked up an undefined `STATUS_CONFIG`
  entry and thrown, since `delivered` didn't exist in either the dashboard's status union type or
  that config before this stage. Fixed by adding `delivered` to `TERMINAL_STATUSES` (so the card is
  removed, matching refused/cancelled/expired's existing removal behavior) alongside the required
  `StatusChip`/type-level additions — a minimal, defensive fix, not a dashboard layout change (the
  task's explicit "no dashboard layout changes" scope for this stage is otherwise honored: no
  drag-and-drop UI, no driver section in Manage, nothing else touched). Reproduced and confirmed
  fixed live (see verification below): before the fix this would have crashed the Queue tab's render
  the instant a dispatched order still on-screen was marked delivered by its driver.
- **Student app**: `RouteProgress` extended to a 4th waypoint (Delivered) — exactly the "designed to
  extend cleanly" case flagged when it was originally built (see Slice C notes). New
  `DeliveredBanner` component, deliberately calmer than `OutForDeliveryBanner` (flagged treatment
  choice): the out-for-delivery banner exists because the student needs to physically act, but
  delivered is just confirming something that already happened, no action required — and it stays
  on the normal tracking layout rather than replacing the whole screen the way refused/cancelled/
  expired do, since this is the successful path, not an exit; the items/delivery cards below still
  read as a receipt. `StatusChip`, `OrderStatus`, and `Order.delivered_at` all gained `delivered`
  support the same way as the dashboard side above.
- **Verified live, end-to-end, nothing mocked**: created a real driver via the actual dashboard API,
  assigned a real `confirmed` order to them, batch-dispatched (confirmed `out_for_delivery` reached
  the student's tracking screen live over WS, banner and route-fill updating with zero refresh,
  exactly as before this stage), then called the driver-token-authenticated mark-delivered endpoint
  and confirmed the 4th waypoint filled and the `DeliveredBanner` rendered live over WS, again zero
  refresh. Separately reproduced the dashboard crash bug above with the Queue tab actually open
  (order accepted, assigned, dispatched, then delivered while the card was on-screen) and confirmed
  the fix: the card disappears cleanly, no console errors. Confirmed the assign/unassign/dispatch
  endpoints' validation (409 assigning a non-`confirmed` order, 403 on an invalid/deactivated driver
  token) and that a retried mark-delivered call is a harmless idempotent no-op. All test data
  (orders, student, driver) cleaned up after verification. `manage.py check` +
  `makemigrations --check` clean; both frontends' `tsc -b` + `vite build` clean.

**Not yet built (explicitly out of scope for Stage 1, per spec)**: any driver-facing app/UI (drivers
have no screen of their own yet — Stage 1 is backend-only, its endpoints exist for a later stage's
frontend to call), the restaurant dashboard's assign/dispatch UI (no drag-and-drop, no driver
section in Manage — Stage 1 built the API it will call), GPS/location tracking of any kind.

## Feature ideas roundup (founder brainstorm, decisions made)

**Explicitly decided NOT to build:** multi-language support — Constructor is an English-only
instruction university, so this doesn't add value at this stage. Revisit only if that context
changes.

**Flagged for later, not now (all legitimate, just deprioritized):**

- Contact/support channel (even a simple email link) — currently zero in-app way to reach the
  founder if something goes wrong with a real order.
- Lightweight ratings (thumbs-up/down or simple stars post-delivery).
- Founder-facing metrics view (orders today/week, per-restaurant) — currently only visible via raw
  Django admin tables.

**Group ordering / shared cart — PAUSED, scope already worked out for whenever it resumes.** Full
version (each participant pays their own share of the service fee) was judged genuinely one of the
harder features in the project — real-time multi-user cart editing, payment splitting, join/finalize
coordination. A scoped-down version was proposed and would capture most of the real value at a
fraction of the effort: one creator shares a link, others join (their own OTP login) and add items
to the same live shared cart (existing WebSocket infra), items tagged by contributor (useful for the
kitchen — "for Alex: X, for Sam: Y" on the dashboard), but only the creator pays and finalizes — no
payment splitting. Degrades gracefully to a normal solo order if nobody else joins. Revisit this
scope when picked back up rather than re-deriving it.

**Approved, build now — ALL THREE DONE:**

1. **Abuse/fraud guardrails, committed `e8d5595`.** OTP requests throttled 3/hour keyed on phone
   number (no session exists yet at that point); order placement throttled 10/hour per student
   (DRF's stock `UserRateThrottle`, subclassed only for scope). Real gap surfaced: `Student` isn't
   built on `AbstractBaseUser`, so lacked `.is_authenticated` which the built-in throttle needs —
   fixed with a one-line attribute. Two derived Django admin columns (cancelled/refused counts per
   student) for manual visibility — deliberately not a scoring/auto-block system, appropriate for
   pilot scale. New Redis-backed `CACHES` setting (Django's built-in backend, no new dependency)
   backs throttle state, on a separate Redis DB index from the Channels layer. Verified live against
   the real Twilio API (4th rapid OTP request → 429) and 10 real Stripe-paid orders placed
   back-to-back (11th correctly throttled, normal fast reordering unaffected).
2. **"Order my usual," committed `3d2b7c0`.** Extracted the existing history reorder mechanism into
   a shared `useReorder()` hook + `ReorderPreviewSheet` (zero behavior change to history's own flow,
   re-verified). "Usual" = the item repeated across the most *distinct orders* (not summed quantity
   — deliberately avoids a one-time bulk order outranking a genuine weekly habit), falling back to
   "Order again" copy when nothing has actually repeated. No card shown for zero-history students.
   Verified live with three real students covering all three cases (repeat pattern, single order,
   zero history).
3. **Referral mechanic, committed `19d2147`.** Unique auto-generated referral codes, applied at
   signup only (flagged UX decision — not retroactively appliable later), service-fee credit granted
   to both sides on the referee's *first paid* order (not signup alone, avoiding free-signup abuse),
   self-referral blocked. New minimal `ProfileScreen` (referral code + share + credit balance),
   reachable from Layout's header. Checkout skips Stripe entirely when a credit covers the fee
   (struck-through price, bold "FREE", clear "Covered by your referral credit" copy — not silent).
   **Real pre-existing bug found and fixed along the way**: a navigation race in
   `CheckoutScreen.placeOrder()` between the explicit post-order `navigate()` call and a separate
   "redirect to /restaurants when cart is empty" effect could silently bounce a just-placed order
   back to the restaurant list instead of confirmation/tracking — affected the *normal Stripe path
   too*, not introduced by this feature, just caught here. Fixed and re-verified. **Deliberate gap,
   flagged not silently decided:** a credit is not restored if the order it covered is later
   cancelled — worth a conscious look if this becomes a real complaint later. Verified live
   end-to-end with two real students at both API and UI levels, including the full "A refers B, B
   pays real money for their first order, both get credited, credit correctly zeroes the fee on the
   next order" loop.

## Go-to-market (not a build task, context only)

Run in parallel with existing WhatsApp groups initially (zero risk to restaurants, strictly
additive). Recruit through the existing group chats. Onboard the busiest, most WhatsApp-fatigued
restaurant(s) first to prove volume before expanding.
