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

**Admin panel is deferred — partially un-deferred.** Founder-facing cross-restaurant monitoring/
analytics is now built as a Django-admin page (see "Founder metrics dashboard"), and restaurant *onboarding* is now
self-service from a founder-issued invite link (see "Restaurant self-service onboarding"; creating a
Restaurant directly in Django admin still works too). But a restaurant managing its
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

- **Restaurant** — name, active menus, `dashboard_token_hash` (SHA-256 of the dashboard
  magic-link token — the raw token is shown once only; regenerable by the restaurant itself and in
  Django admin. See "Security hardening: tokens & realtime")
- **MenuItem** — name, price, restaurant FK; optional `category`, `description`, `sort_order`
  (menu structure, see "Real menus") and the importer-only `import_source`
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

**Superseded — see "Online payment (Stripe Connect)" below.** Students choose **Pay now in the
app** (food + service fee online, food money straight to the restaurant via Stripe Connect), **Cash
on delivery** or **Card on delivery** (only the service fee online). The service fee (€0.75,
`SERVICE_FEE_CENTS`) is identical for every method. Originally only the fee was charged online and
Connect was deliberately avoided; the founder reversed that to sell better to students and
restaurants.

Note: Stripe will eventually require a verified business account (tied to a German legal entity)
before real payouts — doesn't block development (Stripe test mode works fine), but flagged as a
parallel-track item before real launch.

## Auth

Students: phone number + SMS OTP via **Twilio Verify** (decided and built — see Build status below).
Vonage was the other candidate; Twilio Verify won as the purpose-built product (handles code
generation/expiry/rate-limiting) rather than raw SMS. Built behind `apps/students/otp_client.py` so
the provider stays swappable without touching calling code.

Restaurants: simple per-restaurant dashboard access via **token link** (decided and built) —
sent as an `Authorization: Bearer` header for HTTP; WebSockets use single-use tickets minted from
it; only its SHA-256 is stored. Links are `<dashboard>/login#t=<token>`. No account system. See
"Security hardening: tokens & realtime" (supersedes the token-in-WS-URL scheme described in older
entries below).

## Menu data

**Done: see "Real menus" at the end of this file** (5 restaurants, `python manage.py import_menus`).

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
Now on **Django 5.2 LTS**. `requirements.txt` is the human-edited source (bounded ranges);
`requirements.lock` is the pip-compile `--generate-hashes` lock to install from
(`pip install --require-hashes -r requirements.lock`) — regenerate it whenever `requirements.txt`
changes (command in HANDOFF §6). **Pre-release gate:** `scripts/security-audit.sh` (pip-audit on
the lock + `npm audit --omit=dev --audit-level=high` per frontend, gating; `check --deploy`,
report-only). Capacitor stays on the 8.x line (9.x is a native-project migration, not done).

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

- **Slice G (done): "Kitchen Ticket" redesign of the student app** — replaces the Short Walk
  visual language (new palette/type/shape/motion, legacy token aliases kept), adds a bottom tab
  dock and the Home/menu/cart/tracking/orders/login features listed in "Design system — Kitchen
  Ticket" below. Frontend only.

**Bug-fixing pass — committed as `b01a874`** (CartContext fix, WebSocket reconnect, CampusMap NaN
fix, TS strict mode, 3 backend error-handling fixes incl. the security-relevant malformed-token
crash). Working tree is now fully clean — every prior slice (A through F) and this pass are all
committed.

## Design system — "Kitchen Ticket" (student app; supersedes "The Short Walk")

**"The Short Walk" (Navy/Mobility Blue, route-on-a-map concept) was superseded** at the founder's
request ("simple, minimalistic but cool and attractive — not the boring minimal"). Older entries in
this file that mention Navy, Mobility Blue, Healthy Green etc. describe that system; those names
still exist as **legacy aliases** (below), so old code and the restaurant dashboard/driver app are
unaffected. The restaurant dashboard and driver app were **not** restyled — they still use the
Short Walk tokens.

**Concept.** The UI borrows from the physical things a takeaway order already is: the numbered
**kitchen ticket** (dark, perforated, stamped — the tracking screen, order cards, confirmation), the
**menu board** (big, tight Inter headlines), and the **sticker on the bag** (butter-yellow deal
stickers, cart counts, the "Sent!" stamp). Paper and ink, one electric signal colour, and one
sticker colour. Everything is CSS (gradients, masks, transforms) — no blur, no images, no extra
fonts — so it stays fast on a mid-range Android on dorm Wi-Fi.

**Tokens** (`frontend/student-app/src/index.css`, `@theme static`; `.dark` overrides):

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `paper` | `#F4F1EA` | `#0E0D13` | app background |
| `surface` / `sunken` | `#FFF` / `#EBE7DD` | `#1A1922` / `#24222D` | cards, sheets / inputs, chips, skeletons |
| `ink` | `#17151E` | `#F3F1EA` | text |
| `ticket` / `on-ticket` | `#17151E` / `#F7F5EF` | `#2A2738` / same | the dark ticket surfaces |
| `ink-solid` | `#17151E` | `#433C63` | dark fill under white text (selected chips) |
| `signal` / `signal-ink` / `signal-soft` | `#5B3DF5` / `#4A2EE0` / `#EBE6FF` | `#6C55FF` / `#A99CFF` / `#2A2450` | fill / as text / tinted well |
| `sticker` | `#FFD23F` (always ink text) | same | deals, counts, stamps, route fill |
| `ok`, `wait` (+`wait-fill`), `bad` (+`-soft`) | `#0F8A47`, `#9A5B00`, `#C4321F` | `#4FD18B`, `#FFC15A`, `#FF8A7A` | order state only |

- **Colour rules.** `signal` = the one thing to tap next on a screen (primary button, cart bar,
  Track) and anything live/moving (driver marker, out-for-delivery panel, add-to-cart token). Per-row
  add buttons use the quiet `signal-soft` tint so a long menu isn't a column of loud buttons; the
  active tab is a light tint on the dark dock, not signal. `sticker` is for deals/counts/stamps and
  the tracking route fill. `ok`/`wait`/`bad` are for order state (and destructive actions for `bad`)
  only. College colours stay quarantined to drop-off/map contexts. All text tokens are AA on paper
  and surface in both themes.
- **Legacy aliases:** `navy`→`ink`, `navy-solid`→`ink-solid`, `light-grey`→`paper`,
  `mobility-blue`→`signal`, `healthy-green`→`ok`, `diversity-red`→`bad`, `shiny-yellow`→`wait-fill`.
  New code should use the new names.
- **Type.** Inter only, self-hosted with its **optical-size axis**
  (`@fontsource-variable/inter/opsz.css`, same package, +24 KB). Fixed a long-standing bug: the CSS
  asked for `"InterVariable"`, which never matched the package's `'Inter Variable'` @font-face, so the
  self-hosted font had never actually been used. Scale (`@utility`): `text-hero` 34/800/−0.04em
  (home greeting, login), `text-display` 36/800 tabular (order numbers), `text-title` 24/750,
  `text-headline` 18/650, `text-body`, `text-label` 13/600 **sentence case** (the old uppercase
  tracked eyebrow is gone), `text-price` tabular, `text-status`. Inter `cv11`/`ss01` features on.
- **Shape.** Varied by role: 22px cards (`rounded-card`), 16px tiles/thumbnails, 14px inputs, full
  pills for buttons/chips, 28px sheets. Lists are one card with hairline dividers (menu, cart,
  search results), not a stack of cards. Shadows: `shadow-card`, `shadow-lift` (dock, tickets),
  `shadow-signal` (signal buttons).
- **Motion** (tokens `--ease-out`, `--ease-spring`; `animate-pop|rise|tick|stamp|live|shimmer`):
  120ms press scale (`pressable` utility), 200ms state, 320ms entrances. Spring overshoot only on
  things the user just caused (add → stepper, quantity tick, cart-count pop, ticket stamp). The add
  token arcs into the Cart tab (`lib/flyToCart.ts`). `prefers-reduced-motion: reduce` collapses all
  animations/transitions to 1ms and stops loops (verified: live dot `animation-duration: 0.001s`,
  one iteration); flyToCart and smooth scrolling are skipped in JS too.
- **Accessibility.** One `:focus-visible` ring (box-shadow, follows radius). Every control ≥ 44px
  (audited with a DOM script on home, menu, cart, tracking, history, checkout, profile). Logical
  properties (`ms/me/ps/pe/start/end`, `rtl:` variants on chevrons and the route fill); checked with
  `dir="rtl"` forced (the student app has no RTL language yet). No nested link/button in new code.
- **Haptics.** `lib/haptics.ts` — `navigator.vibrate` with four short patterns (tap, select,
  success, warning); no-op on iOS/desktop and under reduced motion. Used on add-to-cart, chips/tabs,
  stepper, swipe-remove, pull-to-refresh, order confirmation and live status changes.

**Components** (`src/components/`): `ui/` Button (`primary|secondary|ink|ghost|danger`,
`lg|md|sm`, `className`), Card (`tone: raised|flat|ink`), Input (sunken well), Badge/StatusChip
(dot + translucent tint; labels Waiting/Cooking/On the way/Delivered/Declined/Cancelled/Timed out),
Sheet (Escape closes, focus moves in), Switch (signal when on), **Chip**, **Skeleton**. Plus
`icons.tsx` (inline line icons), `QuantityStepper` (add "+" that morphs into an ink stepper),
`EmptyState` (line drawing + sticker dot + action), `PullIndicator`, `RestaurantCover`.

**Imagery.** Real photos win (`image_url`). The fallback (`lib/identity.ts` `restaurantArt()`) is a
generated "label": name-hashed hue (kept clear of the signal violet), a plate circle, a diagonal
stripe band and a huge cropped two-letter monogram — all CSS gradients.

**Layout / navigation.** Header: lowercase "cub•eats" wordmark (forced LTR), drop-off chip, theme
toggle. A floating **bottom tab dock** (Eat / Orders / Cart / You; `#cart-icon` lives on the Cart
tab) shows on `/restaurants`, `/restaurants/:id`, `/history`, `/cart`, `/profile`, `/stats`,
`/settings` and is hidden in focused flows (checkout, drop-off, tracking, group, share links).
`Layout` sets `--dock-space`; fixed bottom bars sit at `calc(var(--dock-space) + …)`.

**Screen features added with the redesign** (frontend only, no new endpoints):
- **Home** (`RestaurantsScreen`): time-of-day greeting with the student's name
  (`GET /api/students/me/`), a **live-order pill** (newest placed/confirmed/out-for-delivery order
  from the history endpoint → Track), **your usual** as a ticket card, **instant search** across all
  restaurants, dishes and combos (accent-insensitive, client-side over menus fetched in parallel by
  `hooks/useAllMenus.ts` and cached for 5 min per session), **filter chips** (All, Open now, Deals,
  plus the top dish categories once menus carry `category`), skeletons, empty states,
  **pull-to-refresh** (`hooks/usePullToRefresh.ts`; the browser's own is disabled by
  `overscroll-behavior-y: none`). A dish result links to `/restaurants/:id?dish=<id>`, which scrolls
  to and flashes that dish.
- **Menu**: title panel overlapping the hero, deal sticker banner, category sections with
  descriptions (optional `category`/`description`/`sort_order` on `MenuItem`; one untitled section
  when absent), sticky section-jump chips, combos as ticket rows, floating cart bar with total.
- **Cart**: one divided list with quiet steppers and note chips, a receipt card (food, deal, fee,
  total).
- **Tracking**: the ticket — order number, a headline per state ("Sent to the kitchen", "Cooking
  now", "On its way to you", "Delivered. Enjoy!") with a stamp that lands on each change, a
  Live/Connecting indicator, and the yellow route fill; signal out-for-delivery panel above the
  map; refused/cancelled/expired render as a **voided ticket** (struck-through number + stamp).
  `DeliveredBanner.tsx` was removed (the ticket says it).
- **Orders**: "In progress" (dark tickets with Track) vs "Past orders" (Reorder).
- **Login**: a "front door" hero (stacked ticket/sticker shapes, "Food from town, to your block.").
- **Confirmation**: the ticket gets a "Sent!" stamp (the one earned celebration).

**Still true from the old brief:** no splash/onboarding carousel, no scroll-jacking/parallax, no
glassmorphism/heavy blur, no hover-only affordances (hover styles are `@media (hover: hover)` only),
every primary action is a visible tap target (swipe gestures are shortcuts with a hint line), and it
must stay faster and clearer than posting in a WhatsApp group. Easter eggs are explicitly not built
yet (founder: later).

**Not restyled beyond the tokens:** checkout's internals (`CheckoutScreen`, `PaymentStep`,
`StepProgress`, `DeliveryTimePicker`), `GroupScreen`, `LocationPickerScreen`/`CampusMap`, `Stats`,
`Profile`, `Settings`, `OrderFeedbackPanel` — they pick up the new palette, type and shapes through
the aliases and shared primitives; a dedicated pass on each is a follow-up.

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
- ~~Stale "no AI/stock photos" docstrings in `RestaurantAvatar.tsx` / `lib/identity.ts`~~ — cleaned
  up in the Kitchen Ticket redesign (both files rewritten).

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
- **Stage 3 — code BUILT, remote push still blocked on Stage 2 (see "iOS Live Activity & widget").** Original note: Live Activities has no free-tier path at all,
  since it needs the Push Notifications entitlement as a prerequisite regardless of implementation
  approach. Scope reminder for whenever this resumes: needs a Widget Extension target added
  directly in Xcode (ActivityKit + WidgetKit, native Swift — not addable through Capacitor config
  alone), a custom Capacitor plugin to start/update/end the activity from React code, and
  backend support for Apple's Live-Activity-specific APNs push payload format. Treat as its own
  dedicated multi-session effort, not a quick add-on to Stage 2.

**Also still open, unchanged by this decision:** the tunnel-based real-phone testing (Cloudflare
Tunnel/ngrok) requested earlier remains the right way to test on real devices *before* any of this
Capacitor work, and is a useful sanity check even after it's built.

## Driver flow (un-defers DriverAssignment + the `delivered` state, both out-of-scope since project start)

Long-deferred piece of the original scope, finally being built. Confirmed layout: dashboard splits
horizontally — **top region: new/unassigned orders** (existing accept/refuse behavior, unchanged),
**bottom-left: accepted orders awaiting a driver**, **bottom-right: one dotted zone per driver**.
Staff drag an order from bottom-left into a driver's zone (assigns, doesn't dispatch yet — order
stays `confirmed`); each driver zone has its own "Out for Delivery" button that batch-dispatches
every order currently in that zone at once (matches how a driver actually works — several orders on
one trip). Driver's own simple app (token/magic-link access, same no-account pattern as restaurants)
shows their assigned batch grouped by college, color-coded by college, sorted by block within a
college, block letter prominent, tap-to-call per order, and a "Delivered" action per order that
closes the loop.

**GPS live tracking (Stage 4, deliberately last) will show on both the student app AND the
restaurant dashboard.** Flagged limitation to keep in mind when that stage is built: continuous
background GPS while a driver's phone is locked/backgrounded is unreliable in browsers (same
category of platform limitation that pushed the student app toward Capacitor) — MVP approach is
foreground-only tracking (driver keeps their app open during their round), with a Capacitor wrap for
the driver app as a possible later upgrade for reliable background tracking, same pattern as the
student app.

**Staged plan:**
- **Stage 1 — DONE, committed `a97ed24`.** Backend foundation only, no UI for any of this yet.
  - `Driver` model (`apps/restaurants/`): restaurant FK, name, `token` (UUID, same magic-link
    pattern as `Restaurant.dashboard_token`), `is_active`.
  - **Scoped decision, reversible later**: no separate `DriverAssignment` model — a single nullable
    `Order.driver` FK (`on_delete=SET_NULL`) instead, since v1 never needs multi-driver handoff or
    assignment history. Revisit if that need ever arises.
  - `delivered` added to Order's status choices; state machine extended
    `out_for_delivery -> delivered`, only reachable from `out_for_delivery`, same
    idempotent/audit-logged pattern as every other transition. `Order.delivered_at` added.
  - Backend endpoints (restaurant-scoped, same auth as existing dashboard views): driver roster
    CRUD, assign an order to a driver (sets `Order.driver`, does NOT change status), unassign
    (remove from a zone pre-dispatch), batch-dispatch (transitions ALL of a driver's currently-
    assigned `confirmed` orders to `out_for_delivery` atomically, each still audit-logged
    individually). New `DriverTokenAuthentication`/`IsAuthenticatedDriver` for driver-authenticated
    endpoints (separate from the restaurant's own token): GET their own out_for_delivery orders,
    POST mark-delivered per order.
  - WebSocket: assignment/unassignment changes broadcast to the restaurant dashboard (multi-staff-
    tab sync, ready for Stage 2's UI); `delivered` transitions broadcast to the student's existing
    `OrderStatusConsumer`.
  - Student app: `RouteProgress` extended to a 4th waypoint (Delivered) — this was explicitly
    designed back in Slice C to extend cleanly for exactly this moment, confirmed a small addition,
    not a redesign. `StatusChip` gained a `delivered` entry.
  - **Real bug found and fixed during verification**: the restaurant dashboard's Queue tab crashed
    when a `delivered` WS push arrived for a card still on-screen — a pre-existing quirk where
    `out_for_delivery` cards were never auto-removed. Fixed by adding `delivered` to
    `TERMINAL_STATUSES`; reproduced and confirmed fixed live before committing.
  - Verified live, fully end-to-end: real driver created via the roster API, a real confirmed order
    assigned then batch-dispatched (student's tracking screen updated live via WS, zero refresh, 4-
    waypoint RouteProgress advancing correctly), then marked delivered via the driver-authenticated
    endpoint (not the restaurant's token) with the live WS push reaching the student and the 4th
    waypoint filling. Both frontends and backend build/check clean throughout.
- **Stage 2 — DONE, committed `1c0d83b`.** Dashboard restructure + driver roster UI.
  - Driver roster UI added to the Manage tab (same CRUD pattern as menu items/deals) — each row
    shows a copyable token. **Deliberately a raw token, not a fabricated login link** — Stage 3 (the
    driver's own app) doesn't exist yet, so a real URL would just 404; becomes a real link
    automatically once Stage 3 ships.
  - Queue tab restructured into the 3 regions as specified: new/unassigned orders (top, unchanged
    accept/refuse logic), accepted-awaiting-driver (bottom-left), one dashed-border zone per active
    driver (bottom-right) with its own batch-dispatch "Out for Delivery" button.
  - Drag-and-drop built on the **native HTML5 Drag and Drop API — no new dependency**, reasonable
    given this is a staff-operated desktop/tablet dashboard, not the mobile-first student context.
    Supports both assign (drag into a zone) and unassign ("Remove from zone" action).
  - **Real bug found and fixed**: dispatched (`out_for_delivery`) orders used to stay on-screen,
    relabeled in place — harmless in the old flat list, but wrong in the new 3-region model since
    `out_for_delivery` doesn't belong in any of the three regions. Fixed by extending the removal
    set so a batch dispatch clears the card from every open tab immediately.
  - **Verified live, thoroughly**: a real driver created through the UI, a real order dragged into
    their zone using genuine `DragEvent`/`DataTransfer` objects (mouse-simulated dragging doesn't
    reliably trigger native HTML5 DnD, so real drag events were dispatched directly against the live
    DOM), confirmed via network logs that the actual assign endpoint fired (not just a UI state
    change), cross-tab live sync verified in **both directions** (assign and unassign) across two
    genuinely separate open dashboard tabs with zero reload, and batch-dispatch confirmed to update
    both dashboard tabs and the student's tracking screen live. Frontend-only change (restaurant-
    dashboard), confirmed no backend/student-app files touched.
- **Stage 3 — DONE, committed `0552de3`.** The driver's own app.
  - New `frontend/driver-app` — genuinely minimal: one screen, no tabs. Magic-link login at
    `/login/<token>` (now a real working link, since Stage 2's roster token is real). New
    driver-scoped serializer exposing the student's phone number (same pattern as
    `OrderDashboardSerializer` for restaurants, scoped to the driver's own assigned orders only) and
    a new `DriverConsumer` WebSocket (same token-auth pattern as `RestaurantDashboardConsumer`) for
    live dispatch pushes.
  - Orders grouped by college, color-coded by college (`primary_color`/`secondary_color`, reused
    directly), sorted by block within a college, block letter large/prominent per card (a "•"
    fallback for single-point colleges like Nordmetall that have no block). Large tap targets
    throughout (Call, Delivered) — deliberately built for one-handed, outdoor, on-the-move use, not
    polished chrome.
  - **Real bug found and fixed**: the driver app's dev origin was missing from
    `CORS_ALLOWED_ORIGINS`, so the first login attempt failed as a raw browser CORS error before
    ever reaching Django (not a clean 401) — fixed in `config/settings.py`.
  - **Design-system discipline self-caught mid-implementation**: nearly made Healthy Green the
    app's default button color (since the Delivered action needed it), which would have silently
    broken the "Healthy Green reserved for confirmed/out_for_delivery/delivered" rule the moment any
    second button appeared anywhere in the app. Kept `primary` on Mobility Blue (consistent with the
    other two apps) and gave Delivered its own dedicated `success` variant instead.
  - **Verified live, fully**: real magic-link login, three real orders across three different
    colleges (Krupp/Mercator/Nordmetall) batch-dispatched while the driver app sat open — all
    arrived via the live WS push with correct grouping/color-coding/block-sorting including the "•"
    fallback. Tap-to-call confirmed resolving to the correct student's number. Marking an order
    delivered removed it from the driver's list and the student's tracking screen (watched live the
    whole time) advanced to "Delivered" with zero reload.
- **Stage 4 — DONE, committed `1115d01`. Driver flow is now fully complete — all 4 stages built,
  verified live, committed.**
  - `Driver` gained live position fields (lat/lng/updated_at). New driver-authenticated endpoint to
    push position updates; **only accepted/broadcast while that driver has at least one active
    `out_for_delivery` order** — verified live both directions (`{"stored": false}` before dispatch
    and again after delivery), so a driver's location is never even stored outside the narrow window
    it's actually needed, not just hidden in the UI.
  - Driver app: `watchPosition`-based sharing every 5s while an active dispatched order exists,
    foreground-only per the documented platform limitation, with a real-context permission prompt
    (not a bare browser dialog) and automatic stop when no active orders remain.
  - Student app: `DriverMap` (reusing the existing Leaflet/OSM setup, no new dependency) renders
    only during `out_for_delivery` — a Mobility Blue live driver marker plus a Navy fixed drop-off
    pin, updating over the existing WebSocket connection. Confirmed absent while `placed`/`confirmed`
    and gone again once `delivered`.
  - Restaurant dashboard: new "Live drivers" map showing all of that restaurant's currently-active
    drivers at once, updating in real time.
  - **Minor cleanup caught along the way**: a stray unreachable `return expired_count` line left
    over from an earlier edit, sitting dead after `batch_dispatch`'s own return — removed.
  - **Verified live, full checklist, nothing mocked**: no map while `placed`; map + live driver
    marker appear during `out_for_delivery`; both the student's map and the restaurant dashboard's
    map update in real time as the driver's position changes (confirmed the marker moving to a
    second position on both surfaces); broadcasting stops immediately on `delivered`; map disappears
    on the student side once delivered. All three frontends + backend build/check clean throughout.

**Driver app UI tweaks — DONE, committed `f239376`.** Call button changed to an icon-only green
circular phone button (same `tel:` destination, accessible name preserved via `aria-label` —
confirmed via the accessibility tree, not just visually); payment label simplified to just "Cash" or
"Card" instead of the longer phrasing. **Flagged color-usage exception**: the green phone icon
technically overlaps with Healthy Green's reservation for `confirmed`/`out_for_delivery`/`delivered`
status only — treated as a deliberate, flagged exception (green-for-call is a near-universal UI
convention) rather than a silent rule violation, consistent with how this project has always handled
judgment calls against its own established rules.

**Multi-language support (restaurant dashboard) — DONE, committed `db6e842`.** React-i18next
across EN/DE/TR/AR, real RTL layout mirroring for Arabic (verified header, cards, buttons, toggle,
forms all physically flip, not just text direction). **Translations are machine-drafted, flagged
for native-speaker review before real restaurant staff see them** — not production-final as-is.
**Real bug found and fixed live**: a cross-language plural-fallback gap — Arabic's missing `zero`
plural category was leaking raw English text for zero-count strings. Fixed and re-verified.

**Live-tracking ETA + route line — DONE, committed `51bae14`.** Haversine-based ETA on the
student's tracking screen ("~N min away", 12 km/h assumed campus driver speed — walking/biking
pace, no external routing API), plus a dashed Mobility-Blue route line between driver and drop-off
on both the student's map and the restaurant dashboard's live-drivers map. Required one real backend
extension: drop-off coordinates now flow through the existing `driver.location` WebSocket broadcast,
needed to support the dashboard's multi-order-per-driver case (each order's own drop-off, not a
single implicit one). Verified live with a real decreasing-distance sequence (confirmed ETA actually
dropping: ~4 min → ~3 min → ~1 min, not just rendering a static number), route line/markers
confirmed via direct DOM inspection on both maps (screenshots were visually ambiguous — a cropped/
off-frame marker was investigated rather than assumed fine), and both correctly disappear together
once the order is delivered.

**Bundle meals — DONE, committed `afc2d87`.** Un-defers the combo-pricing feature explicitly
scoped out of the original Deals/Offers work. Confirmed design: a bundle is its own addable unit
(e.g. "Chicken Doner + Fries Combo — €8"), not automatic detection of individually-added items —
simpler and more transparent, avoids ambiguous cart-scanning logic.

- **Backend**: new `Bundle`/`BundleItem` models (restaurant FK, name, fixed price, constituent
  items+quantities). `OrderItem` extended with `bundle`/`is_bundle`/`bundle_items_snapshot` — same
  audit-snapshot pattern already used for `MenuItem`/`Deal` throughout the codebase, so an edited or
  deleted bundle never retroactively changes a past order. Order placement accepts either
  `menu_item_id` or `bundle_id` per line. Dashboard CRUD endpoints, same cross-restaurant scoping
  pattern as everything else. Bundles exposed on the public menu endpoint.
- **Restaurant dashboard**: new "Bundles" section in Manage (item picker + quantity steppers, image
  upload reusing the existing mechanism), localized in all 4 languages as part of the same slice
  (not left behind for later). Queue tab's `OrderCard` shows a bundle as a grouped, kitchen-ready
  unit (constituents listed, not just a price) — kitchen needs to know exactly what to prepare.
- **Student app**: dedicated Bundles section on the menu screen, visually distinct from individual
  items. `CartContext` reworked as a discriminated union so bundle and menu-item lines coexist
  safely and type-check correctly. Cart/Checkout/Tracking/History all render a bundle as itself
  (name + constituents + fixed price), never flattened into its individual parts.
- **Real bug found and fixed live**: a DRF `ListSerializer` quirk — `html.is_html_input` special-
  cases any object with a `getlist()` method, which a mutated `QueryDict` still has even after being
  reassigned a genuine parsed Python list — silently discarded the bundle's item list on every
  multipart (image-upload) create, with no error, just an empty bundle. Fixed by rebuilding a
  genuine plain dict before validation. Caught during real dashboard verification, not theoretical.
- **Deliberate scope decision**: reorder gracefully skips bundle lines rather than attempting to
  reconstruct them — flagged as an interim decision, not necessarily final; revisit if this becomes
  a real user complaint.
- **Verified live, fully end-to-end, nothing mocked**: created a real bundle from real menu items
  through the dashboard UI, added it to a real cart alongside a plain menu item (mixed-cart case),
  placed a real Stripe-confirmed order, and confirmed correct display — as a bundle, not flattened —
  across all five surfaces: cart, checkout, the dashboard's kitchen-view Queue card, the student's
  tracking screen, and order history. Confirmed reorder skips the bundle line gracefully rather than
  crashing or misrepresenting it. Both frontends and backend build/check clean throughout.

## Friend-testing bug fixes (first real external testing round)

**Bug 1 — refusal decline message never reached students, fixed, committed `8775734`.** Root
cause confirmed via full-stack trace, not guessed: the composed refusal reason was written only to
`OrderStatusEvent.reason` (the audit log) and was **never actually wired to anywhere a student could
see it — not in any commit since the refuse feature was first built.** New `Order.decline_message`
denormalized field (same pattern as the existing status timestamps), wired into both the REST fetch
and the WS payload. Verified live: refused a real order with a real reason via the dashboard, watched
the exact composed string appear on the tracking screen over a live WS push.

**Bug 2a — address-suggestion dropdown rendering behind the map, fixed, same commit.** Leaflet's
internal panes (z-index up to 600-700) weren't contained in their own stacking context, so they
outranked the dropdown's `z-20`. Fixed with `isolate` on the map's wrapper. Verified via
`elementFromPoint()` at the DOM level, not just visually.

**Bug 2b — custom-location orders failing AFTER a successful Stripe charge, fixed, same commit.
Real money-risk finding, not just a UX bug**: a raw Leaflet pin-drop coordinate (15+ significant
digits) blew past the `max_digits=11` ceiling that was only ever sized for Photon's ~7-decimal
search-result precision — DRF rejected the order *after* the card had already been charged.
Fixed by switching to `FloatField` (no digit-count ceiling to outgrow a third time) rather than
picking another arbitrary limit. Also fixed the error messaging itself per explicit instruction: a
failure at this stage is now always framed as "payment went through, order placement didn't" —
never as an ambiguous message that could read as a card decline.
**Action item for the founder, not resolved by the code fix**: any real charge captured before this
fix, for an order that then failed to create, has no corresponding `Order` row — meaning the
platform's own auto-refund mechanism never ran (it only triggers on an order's own state
transitions). Check the Stripe test dashboard for successful PaymentIntents from the friend-testing
session with no matching `Order.stripe_payment_reference`, and refund those manually. No real money
was at risk (test mode), but the same bug class in production would need this exact manual recovery
step.

Both `manage.py check`/`makemigrations --check` and the student-app build (`tsc -b` + `vite build`)
clean throughout. Test data cleaned up; three unrelated `vite.config.ts` tunnel-testing changes were
correctly left out of this commit's scope.

## Student name

**DONE.** `Student.name` (nullable — existing students unaffected). Collected right after OTP
verification if still empty (`OtpLogin`'s new "name" step, sequenced after the existing referral
notice so a brand-new student can hit both); editable later from `ProfileScreen`. Both paths PATCH
`/api/students/me/` (`StudentProfileUpdateSerializer`, renamed from the old notification-only
serializer now that it handles both). Surfaced alongside the phone number already exposed on
`OrderDashboardSerializer` (restaurant) and `DriverOrderSerializer` (driver), plus the WS `order.new`
push — null shown as phone-only, no placeholder text.

Verified live: real signup flow (Twilio's own send/verify calls stubbed — same documented blocker as
elsewhere in this file — everything else, including the actual PATCH and DB write, hit the real
backend) through the real name step, confirmed persisted in Postgres; a real order for that student
showed the name on both the real dashboard and driver app; ProfileScreen edit re-verified separately.
All three frontend builds and backend checks clean.

## Bundle time-limited availability

**DONE.** `Bundle.starts_at`/`ends_at` mirror Deal's field shape exactly, just optional as a pair
(both set together or both null — enforced in `DashboardBundleWriteSerializer.validate`) rather than
always-required like Deal. One-time manual window, not recurring — confirmed explicitly. Outside the
window the bundle disappears from the public menu endpoint only; the dashboard's own bundle list is
unfiltered, so a restaurant always sees and can edit it (re-enabling is just editing the times back
into the future, no separate action). Same time-window check re-run server-side at order placement
(`OrderCreateSerializer.validate_items`) — never trusts that a `bundle_id` reaching that endpoint was
actually visible when the client loaded the menu.

Dashboard: `BundleForm` gained the same `starts_at`/`ends_at` datetime-local pair as `DealForm`, and
`BundleRow` reuses `DealRow`'s exact status-label logic — both extracted into a shared
`lib/schedule.ts` (`toDatetimeLocal`/`scheduleStatus`) rather than copy-pasted twice, reusing the
existing `dealRow.startsAt`/`ended`/`activeUntil` translation keys since the wording was already
generic. Clearing an existing window (both fields emptied on an edit) sends explicit empty strings,
which the write serializer normalizes to `null` — a key genuinely absent from the request still means
"leave unchanged," same as every other partial-update field in this app.

Verified live: created a bundle with a real 5-minute window via the dashboard UI, confirmed visible
on the public menu endpoint inside it; shrank the window to already-ended and confirmed it vanished
from the public menu while the dashboard still showed and could edit it (status label correctly
switched "Active until…" → "Ended"); a crafted order request for the now-outside-window bundle was
rejected server-side; extended the window via the real edit form and confirmed the bundle reappeared
on the public menu. Backend checks and the dashboard's build clean throughout. Test data cleaned up.

## Restaurant order history tab

**DONE.** New third dashboard tab (Queue/Manage/**History**) — the restaurant's own full order
history, every terminal state (`delivered`/`refused`/`cancelled`/`expired`), separate from Queue
(live, WS-driven, `placed`/`confirmed` only). `GET /api/dashboard/orders/` (reuses
`OrderDashboardSerializer`, no new shape needed), unpaginated (matches the student app's own
`/orders/mine/`, fine at pilot scale). Two combinable query params: `q` (free-text, OR-matched
server-side across order number/student name/phone/driver name — one search box covers all four
lookups the task called out, since staff searching "some order for Alex" don't know which field will
match) and `status` (exact, restricted to the four terminal values).

Dashboard: search box + status dropdown (debounced 300ms, same pattern as the student app's Photon
address search), each row collapsed to number/student/items-summary/status/driver/date, tap to expand
to full detail (drop-off, payment, full item list, discount, and — only when refused — the exact
decline message the student saw). No new modal/sheet component — expansion is inline, matching how
`DealForm`/`BundleForm` already render inline rather than in an overlay.

Verified live: 5 real orders driven through `place_order()`/`transition_order_status()` across all 4
terminal states and 2 different drivers, confirmed each filter (order number, student name, phone
fragment, driver name, status, and a combined AND) returned exactly the right subset both via direct
API calls and the real rendered UI, confirmed row expansion shows the correct decline message for a
refused order. Backend checks and the dashboard's build clean. Test data cleaned up.

## Restaurant analytics tab

**DONE.** New dashboard tab, next to Manage — restaurant self-service analytics, same "restaurant
looking at itself" scope boundary as the rest of Manage (founder-facing cross-restaurant analytics
stays deferred). Deliberately one insight for now, not a sprawling dashboard: most-ordered items over
the last `ANALYTICS_TOP_ITEMS_WINDOW_DAYS` days (default 30, configurable), ranked by total quantity,
oriented at stock planning ("we sell a lot of X, keep more in stock").

`GET /api/dashboard/analytics/top-items/` counts by the item's frozen `name` (not `menu_item_id` —
that FK is `SET_NULL` on deletion and explicitly documented as "for analytics, not authoritative", so
grouping by id would silently merge every deleted item's history into one bucket). A bundle line is
expanded into its real constituent items (`bundle_items_snapshot`) each multiplied by the line's own
quantity, rather than counted under the bundle's own name — a restaurant restocks chicken, not
"Buddy Menus," so this is what actually makes the stock-planning framing true. Excludes orders that
never got fulfilled (`refused`/`cancelled`/`expired` — never consumed real stock); everything else in
the window counts, including a still-`placed` order. Capped at the top 20 items.

Dashboard: a single ranked list, count + proportional bar per item (Navy, not Mobility Blue — a
static data bar is neither this screen's primary CTA nor genuinely "in motion," so the reserved color
doesn't apply despite being the screen's main visual element).

Verified live with hand-computed expected totals: 3 new delivered orders (5× Falafel Wrap each), 1
refused order (100× Chicken Doner, confirmed excluded), 1 delivered bundle order (3× Buddy Menu,
confirmed expanded into +6 Chicken Doner/+6 Fries), 1 order backdated 40 days (50× Fries, confirmed
excluded by the window) — the endpoint's returned counts matched hand-calculated totals exactly
(Falafel Wrap 16, Chicken Doner 10, Fries 9), correctly ranked, and the real dashboard UI rendered the
same numbers with correctly-proportioned bars. Also verified the empty state on a restaurant with no
orders in the window. Backend checks and the dashboard's build clean. Test data cleaned up.

## Missed-order escalation (restaurant side)

**DONE.** Problem: a restaurant that doesn't notice a new order loses the student. Two layers:

- **Dashboard alarm (client-side).** `EscalationProvider` (`restaurant-dashboard/src/context/
  EscalationContext.tsx`) is mounted in `DashboardLayout`, so it works on **every tab**, not just
  Queue (staff are often on Manage/History when an order lands, and QueueScreen's WS is unmounted
  then). It keeps its own minimal view of `placed` orders: its own WS connection (reconnect with
  backoff + refetch on reconnect) plus a 15 s REST refetch safety net. An order `placed` for
  ≥ `ESCALATION_ALARM_SECONDS` (default 60) is "overdue": repeating loud square-wave alarm (~1 s
  burst every 2.5 s), Shiny-Yellow pulsing halo + "Waiting m:ss" strip on the card, a yellow
  banner on every tab listing the order numbers (with a "Go to Queue" link off-Queue), and a
  flashing tab title — all until every overdue order is accepted/refused/cancelled/expired. A soft
  chime plays on every `order.new`. Tones are synthesized with Web Audio (`lib/alertSound.ts`),
  no audio assets. Autoplay policy: sound needs a gesture, so there's an "Enable sound alerts"
  button (preference persisted in `localStorage` `cubeats-dashboard.soundAlerts`) and a warning
  banner whenever sound isn't running; after a reload with the preference on, the first
  tap/keypress anywhere silently re-unlocks it. A header "Sound: on/off" toggle turns it off.
  "Overdue" is computed from `placed_at` with a server-clock offset (`server_time` from
  alert-settings), so a skewed tablet clock doesn't alarm early/late. The overdue array's identity
  only changes when the overdue *set* changes, so consumers (QueueScreen + its Leaflet map) don't
  re-render every second.
- **SMS escalation (backend).** `Restaurant.alert_phone` (new; E.164 validator, blank = SMS off —
  Restaurant had no phone field before). `services.escalate_unaccepted_orders()` sends ONE SMS
  ("CUB Eats: order #ABC123 has been waiting 2 min — open your dashboard") for each order still
  `placed` after `ESCALATION_SMS_SECONDS` (default 120). Idempotency: `Order.escalation_sms_sent_at`,
  claimed via a conditional `UPDATE … WHERE status='placed' AND escalation_sms_sent_at IS NULL`
  *before* sending (DB picks the winner between overlapping sweeps or an accept racing the
  sweep), autocommitted before the network call (commit-then-side-effect). **Deliberately
  at-most-once**: a failed send is logged at ERROR and not retried (a duplicate SMS is worse than
  none; the dashboard alarm is the primary channel). One failing order never stops the batch.
  Sender is `apps/orders/sms_client.py` (Twilio Messages API, `TWILIO_SMS_FROM`, mirrors
  `otp_client.py`); placeholder/missing creds → logs the would-be SMS at WARNING instead of sending.
  Runs in the existing sweep thread via `scheduler.run_sweeps_once()` (escalation first, then
  expiry, each isolated in its own try) and as the `escalate_unaccepted_orders` management command
  for cron/Daphne-direct deployments (note: such a deployment now needs **both** that command and
  `expire_stale_orders` scheduled). The SMS lands between `ESCALATION_SMS_SECONDS` and
  `+ ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS` after placement.
- **Timing invariant:** both thresholds must be `< ORDER_EXPIRY_MINUTES*60`, enforced by a system
  check (`apps/orders/checks.py`, `orders.E001`) — `manage.py check`/runserver fail loudly.
- **Endpoint:** `GET/PATCH /api/dashboard/alert-settings/` (restaurant token; no id in the URL —
  only ever `request.user`, so cross-restaurant editing is structurally impossible). GET returns
  `alert_phone`, both thresholds and `server_time`; PATCH accepts `alert_phone` only (inner spaces
  stripped before validation). Edited in the Manage tab (`AlertPhoneCard`, input forced `dir="ltr"`)
  and in Django admin (`alert_phone` also in the list view; `escalation_sms_sent_at` read-only on
  Order). Strings localized EN/DE/TR/AR (Arabic with full plural categories) — machine-drafted,
  needs native review like the rest.
- **Colour calls:** overdue = Shiny Yellow (still `placed`/pending); urgency comes from pulse/fill,
  not Diversity Red (reserved). The sound warning is a Navy-tinted strip with a secondary button.
- **Tests:** `apps/orders/tests/test_escalation.py` + `apps/restaurants/tests.py` — sent once
  after threshold, not before, not for accepted/refused, not without phone, lost-claim race, send
  failure logged + batch continues + not retried, escalation crash doesn't stop expiry, placeholder
  creds log-not-send, configured client hits `messages.create`, management command, timing check,
  alert-settings scoping/validation/auth. Twilio always mocked. Run `python manage.py test`.
- **Verified live** (real Postgres/Redis/runserver/Vite, headless Chrome DOM dump): a backdated
  order produced the flashing tab title, overdue banner, pulsing card with live "Waiting 1:29",
  and the sound-off warning; the sweep logged exactly one would-be SMS across several ticks;
  accepting cleared every alarm signal; Manage rendered the saved phone; a non-E.164 PATCH → 400.
  **Not verified:** actual audible output (headless, no gesture) and a real Twilio send (placeholder
  creds / unfunded account — same blocker as OTP).
- **Open decisions:** at-most-once vs retry-on-failure; whether the SMS should also go out when
  the restaurant is marked closed (currently yes — a placed order exists, so someone should know);
  a second-tier escalation (e.g. to the founder) is not built.

## Restaurant end-of-day report

**DONE.** A fifth dashboard tab, **Report**, gives a closing-time summary for one day, defaulting
to today. It has a date picker plus previous/next buttons, and future days are blocked. It is a
separate tab rather than part of Analytics. Analytics shows a rolling 30-day view for stock
planning. Report is a single-day close-out with its own date control and a Print action.
Combining them would put a day picker next to a 30-day window it doesn't control, and printing
the report would also print the unrelated chart.

`GET /api/dashboard/report/daily/?date=YYYY-MM-DD` (`DashboardDailyReportView`). The numbers are
computed in `apps/orders/reports.py` (`build_daily_report`) and the view stays thin. The token
does all the scoping: there is no restaurant id anywhere in the request, so one restaurant cannot
read another's report. `date` is optional and must be strict `YYYY-MM-DD`. Malformed or
impossible dates return **400**, and so do **future dates**. The reasoning: a future day can
only ever produce zeros, and a clear error exposes a client clock or timezone bug instead of
hiding it.

Decisions:
- **Day = `placed_at` in Europe/Berlin** for every number on the report. Using one rule means
  the sections always reconcile with each other. An order placed at 23:50 and delivered at 00:10
  counts on the day it was cooked. Day boundaries are each date's local midnight, not start plus
  24 hours, so the DST days are correctly 23h and 25h long. The zone is the explicit
  `REPORT_TIMEZONE` constant, deliberately not read from `settings.TIME_ZONE`. The dashboard
  also computes "today" in Berlin rather than in the browser's timezone.
- **Money counts only `delivered` orders.** Refused, cancelled and expired orders were never paid
  for at the door. Placed, confirmed and out_for_delivery orders show only as an "In progress"
  count, with a note that they're not in the money yet. That explains a mismatch if the owner
  closes while a driver is still out.
- **New single source of truth for an order's total: `apps/orders/totals.py`.** Before this, the
  backend never computed an order total after placement. `place_order` computes a subtotal from
  the live sellables only to feed `Deal.compute_discount`. The new module defines:
  `food_subtotal` = Σ snapshotted `OrderItem.price × quantity` (a bundle line uses its own frozen
  bundle price), and `net_total = food_subtotal − Order.discount_amount` (the frozen deal
  discount). The service fee is excluded because it goes to the platform via Stripe and is never
  collected at the door. It is exposed as ORM expressions (`with_totals(qs)`) so aggregation
  happens in Postgres. All money comes from one `GROUP BY (driver, payment_method)` query. The
  per-method, per-driver and overall totals are all sums of those groups, so they reconcile to
  the cent.
- **Payment methods are data-driven.** Every `PaymentMethod` choice is listed, including zeros,
  so the table looks the same every day. Any stored value that isn't a current choice is listed
  too. Each method carries `collected_on_delivery` (from `COLLECTED_ON_DELIVERY_METHODS`, currently
  cash and card). **A future online "paid in app" method needs no report change**, apart from
  leaving it out of that set. The dashboard shows a localized name per method and falls back to
  the backend label for a method it doesn't know.
- **Per driver:** deliveries, the net per payment method, an explicit `cash_to_collect` (the
  reconciliation number, shown bold) and a total. Drivers are sorted alphabetically. Orders with
  no driver (for example, the driver was later deleted, which sets the FK to null) are grouped
  as **"No driver"**, listed last. The API sends `name: null` and the dashboard localizes it.
- **Service times:** average and maximum for placed → confirmed and confirmed → delivered. They
  cover every order of the day that reached both milestones, whatever its final status.
  Durations are calculated in the database (`Avg`/`Max` of a timestamp difference) and returned
  as seconds.
- **Print:** there are two buttons. **Print** (primary) sets `@page size: A4`. **Print receipt**
  sets no page size, so the thermal printer's paper wins. Print media queries see the page width,
  which is about 72mm on 80mm paper and below `sm:`, so every grid collapses to one column
  without extra code. The `data-print-mode="receipt"` CSS in `index.css` only shrinks the type
  and forces pure black. The app header has `print:hidden`, which has no effect on other tabs.
- Amounts render as `€` followed by the backend's decimal string, the same as every other price
  in the dashboard. They are wrapped in `<bdi dir="ltr">` so "−€1.50" keeps its order inside
  Arabic text. Tables use logical `text-start`/`text-end`. The new strings (`report.*`,
  `layout.tabs.report`) exist in EN/DE/TR/AR, are machine-drafted like the rest, and need
  native-speaker review. Count strings deliberately avoid i18next plurals (`{{n}}`, not
  `{{count}}`), so Arabic's six plural forms can't fall back to English.

**Tests**, in `apps/orders/tests/test_daily_report.py`, with 20
tests. Fixtures go through the real `place_order` / `transition_order_status` /
`assign_order_to_driver` / `batch_dispatch`, and then the timestamps are pinned. The expected
numbers are hand-computed in a table in the module docstring. Coverage: mixed statuses, three
drivers (one deleted, so it becomes "No driver"), cash vs card, percentage and flat deals (with
the deal deleted afterwards, so the snapshot must survive), bundles, live menu and bundle prices
changed afterwards (the report must not change), and 23:30 vs 00:30 Berlin. 00:30 Berlin is still
the previous day in UTC, so this test catches a report that groups by UTC date. Also covered:
DST day lengths, the other restaurant's orders excluded, a stray `?restaurant=` param ignored,
no token, a malformed token and a driver token all rejected, bad and future dates returning 400,
and the default being today. The test suite uses an in-memory channel layer because assignment
broadcasts are synchronous.

Verified live (backend on 127.0.0.1:8102, own DB): seeded 11 orders across two restaurants
through the real services. The API and the rendered dashboard (headless Chrome over CDP) matched
the hand calculation exactly: gross €75.50, discounts €3.90, net €71.60; cash 4 orders / €50.00
net, card 1 / €21.60; Dana 3 deliveries, €24.00 cash to collect, €21.60 card; Emil 1, €8.00; No
driver 1, €18.00; placed→accepted average 3 min 50 s, max 10 min; accepted→delivered average
25 min 12 s, max 30 min. The previous day showed only the 23:30 order. The other restaurant's
€26.70 order never appeared. Also checked: the Arabic RTL rendering, and both the A4 and the
80mm print output as printed PDFs.

## Restaurant share link ("Order on CUB Eats" for WhatsApp groups)

**DONE.** Restaurants already take orders in WhatsApp groups; this gives them a link to post there
that moves students onto the app without asking them to find anything.

- **`Restaurant.slug`** — public, human-readable, unique (`SlugField`, max 60). Auto-generated
  from the name on first save when blank (`apps/restaurants/slugs.py`: ASCII `slugify`, `-2`/`-3`
  suffixes on collision, `restaurant` fallback for names that slugify to nothing, e.g. all-Arabic).
  **Never regenerated on rename** — links already pasted into WhatsApp must keep working; changing
  it is an explicit admin edit (admin: editable, prepopulated from the name on *add* only, shown in
  the list, searchable). Migrations: `restaurants/0010_restaurant_slug` (nullable) →
  `0011_backfill_restaurant_slugs` (RunPython, pk order so the oldest keeps the bare slug) →
  `0012_restaurant_slug_unique` — same 3-step split as `students/0003–0005` (referral codes).
- **Lookup:** `GET /api/restaurants/by-slug/<slug>/` — `AllowAny`, read-only, same exposure as the
  existing public list/menu endpoints (public fields + `slug`, no token). Case-insensitive in effect
  (lowercased before lookup). Closed restaurants resolve (with `is_active: false`); unknown → 404.
- **Config:** `STUDENT_APP_BASE_URL` (settings + `.env.example`, default `http://localhost:5173`).
  `GET /api/dashboard/me/` now also returns `slug` and a ready-built
  `share_url = <STUDENT_APP_BASE_URL>/r/<slug>?ref=wa` — the dashboard never hardcodes the origin.
  **Must be set to the real student-app domain before restaurants share links**, otherwise they hand
  out localhost URLs.
- **Student app `/r/:slug`** (`RestaurantLinkScreen`, under `RequireAuth`): logged-out visitors are
  bounced to `/login` with the full URL as `from` (existing mechanism) and land back on it after
  OTP + name step. Open restaurant → immediate `<Navigate replace>` to `/restaurants/:id` (no
  interstitial). Closed → "X is closed right now" card with **Browse open restaurants** (primary)
  + **See X's menu** (secondary). Unknown slug → "We couldn't find that restaurant" + Browse.
  Network error → retry + browse. Routing change is two additive `<Route>`s in `App.tsx`.
- **Dashboard Manage tab:** `ShareLinkCard` (self-contained, one line in `ManageScreen`): the link
  (`dir="ltr"` so it isn't bidi-scrambled in Arabic), **Share on WhatsApp**
  (`https://wa.me/?text=<encoded message + link>` — no number, so WhatsApp opens its chat picker and
  staff choose the group) and **Copy link** (clipboard, visible-fallback pattern). Prefilled
  message is in the dashboard's current language (`shareLink.message`, EN/DE/TR/AR —
  machine-drafted like the rest; DE addresses staff with *Sie* in the UI but students with *du* in
  the message). **Colour call:** the WhatsApp button is Mobility Blue (this card's CTA), not
  WhatsApp green — green is reserved for order states.
- **Source tag — DONE.** Links carry `?ref=wa`; `RestaurantLinkScreen` records
  `{ref, slug, restaurant_id, at}` in `sessionStorage["cubeats.orderSource"]`; checkout (solo and
  group) sends it as `source` *only if recorded for the same restaurant* (`orderSourceFor`), stored
  on `Order.source` (`OrderSource`: `wa`; unknown values silently dropped, never a 400), shown and
  filterable in admin and on the dashboard history detail.
- **Tests:** `apps/restaurants/tests_share_link.py` — generation, punctuation/umlaut folding,
  collision suffixes, non-Latin fallback, explicit slug kept, rename keeps slug, by-slug API
  (fields, case, closed, 404, read-only), `share_url` from settings, and the real 0009→0011 backfill
  via `MigrationExecutor`.
- **Verified live** (real Postgres/runserver/Vite, headless Chrome via CDP; only the two Twilio
  Verify calls stubbed in-process, per HANDOFF): logged-out `/r/wok-this-way?ref=wa` → `/login` →
  phone → code → name step → landed on `/restaurants/1` with the source recorded; closed
  restaurant card + "Browse open restaurants" → `/restaurants`; unknown slug card; `/r/Wok-This-Way`
  resolved. Dashboard card rendered in all 4 languages (RTL layout in Arabic, URL stays LTR), and
  each `wa.me` href decoded to the right localized message + link. **Not verified:** the actual
  WhatsApp handoff on a phone (headless, no WhatsApp) and clipboard write (headless permission).

## Student stats

**DONE.** A **Stats** screen (`/stats`, linked from Profile) over
`GET /api/students/me/stats/?year=2026 | ?period=all` (default: current local year; bad
year/period → 400; student token required → 403 without).

- **Numbers** (`apps/orders/stats.py`, `compute_student_stats(student, year=None)`): delivered
  orders only (never refused/cancelled/expired or still in flight); strictly `request.user` (no id
  in the URL). Response: `period`, `delivered_orders`, `spent` (`food_net` / `service_fees` /
  `total`, decimal strings, EUR), `favourite_restaurant` (most delivered orders; tie → most
  recently ordered from), `top_dishes` (top 3 by quantity, grouped by frozen name; a bundle counts
  as itself — unlike restaurant Analytics, which expands bundles for stock), `most_common_hour`,
  `most_common_weekday` (ISO 1=Mon…7=Sun; ties → smaller value, deterministic), `drop_offs` (per
  college with its colour, all custom addresses in one bucket), `first_order_at` (first in the
  period), `longest_weekly_streak` (consecutive Mon–Sun weeks, crosses New Year correctly). All
  time-of-day/year logic uses `placed_at` in Europe/Berlin (00:30 on 1 Jan counts for the new year).
- **Single source of truth for money:** `apps/orders/totals.py` — shared with the end-of-day report, which uses its ORM form (`with_totals`); stats uses the Python helpers (`food_subtotal`, `food_net`,
  `service_fee`) — snapshotted `OrderItem.price × quantity` minus frozen `Order.discount_amount`,
  plus `Order.service_fee_amount` (0 when a referral credit covered it). Use it for any future
  money aggregate instead of re-deriving. (`place_order()` computes the same formula from
  sellables before items exist; left untouched to avoid conflicts.)
- **"CUB Eats Wrapped" reuse:** the year-end Wrapped should call this same endpoint with
  `?year=<year>` (or `compute_student_stats(student, year=…)` server-side) and render from it —
  every field is already period-scoped. Add new fields there rather than a parallel computation.
- **UI:** "This year / All time" segmented control (Navy-solid selection, like checkout's cash/card
  chips — a choice, not a CTA), each period fetched once and cached. Cards: orders delivered +
  first order date; spent with an honest breakdown ("Food — paid to restaurants, after deals" vs
  "CUB Eats service fees"); favourite restaurant (→ menu); top dishes; usual time/day; "Where it
  went" with college-colour dots (drop-off context, so allowed); streak (only shown if > 1 week).
  Empty state: "No delivered orders in <year> yet" + **Find something to eat** (+ **See all time**
  on the year view). No animation beyond existing patterns.
- **Tests:** `apps/students/tests_stats.py` — hand-computed fixture (3 delivered 2026 orders with a
  deal discount, a credit-covered fee and a bundle; one of every non-delivered status with ×100
  quantities; a 2025 order; another student's ×500 order): year/all-time/2025 totals, tie-breaks,
  Berlin year boundary, streak across New Year, empty state, other student never included,
  unauthenticated / bad token / restaurant token rejected, bad params → 400.
- **Verified live:** seeded orders for a real student; `/profile` → **Your stats** → numbers
  rendered matched hand-computed values (2026: 3 orders, €41.85 food + €1.50 fees = €43.35; all
  time: 4, €44.35 + €2.25 = €46.60, favourite flips to Bella Burger by the recency tie-break); empty
  state checked with a zero-order student.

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
  onto it (fixing the app-closed gap), and built the rush-hour alert feature on top (rate-limited
  per restaurant to prevent notification fatigue).
  - Backend: real VAPID EC key pair (see `.env.example` for the regenerate command), served to the
    frontend via `GET /api/push/config/` (same config-endpoint pattern as the Stripe fee config). New
    `PushSubscription` model (Student FK, endpoint/p256dh/auth — exactly what the browser's
    `PushSubscription.toJSON()` returns) + `POST /api/push/subscribe/`, upserted on `endpoint` (not
    per-student) so a subscription migrating to a different logged-in student on the same browser
    reassigns instead of duplicating. `send_push_to_students()` (`apps/students/push.py`) uses
    pywebpush; a clean 404/410 from the push service (dead subscription — uninstalled, permission
    revoked) deletes the row. **Real bug caught during live verification, not theoretical**: the
    first version only caught `WebPushException`, but a malformed `p256dh`/`auth` pair raises a bare
    `ValueError` from the encryption step (and a genuinely unreachable host raises
    `requests.exceptions.ConnectionError`) — neither is a `WebPushException`, so either would have
    propagated out of the loop and aborted the push to every *other* student in the same broadcast.
    Broadened to a catch-all around each individual send, logged (not silently swallowed) since unlike
    a clean 404/410 this could be a real bug. `out_for_delivery` now also fires
    `send_push_to_students()` from `transition_order_status`, deferred to `transaction.on_commit`
    (same rollback-safety pattern as the existing WS notify and the refund attempt) — best-effort,
    never blocks the transition itself.
  - Rush-hour alert: `POST /api/dashboard/rush-hour-alert/` (dashboard-token scoped, same auth as the
    other dashboard endpoints), a `RushHourAlertThrottle` (DRF `UserRateThrottle`, custom scope,
    `RUSH_HOUR_ALERTS_PER_DAY` — 3/day default, configurable) — needed `Restaurant.is_authenticated =
    True` added (same reason as the pre-existing `Student.is_authenticated`: `UserRateThrottle` needs
    it to decide whether to key on `request.user.pk`). Broadcasts campus-wide (all students with a
    subscription, not restaurant-followers — v1 scope per the spec above). Dashboard gets a simple
    "Rush hour alert" header button that expands an inline panel (optional custom message, defaults to
    a generic "quiet right now" nudge naming the restaurant) — no new component library needed, reused
    the existing `Card`/`Button`.
  - Frontend: switched `vite-plugin-pwa` from `generateSW` to `injectManifest` (`src/sw.ts`) —
    `generateSW`'s auto-generated Workbox service worker has no hook for custom event listeners, and a
    real `'push'` handler is the entire point. New `tsconfig.sw.json` (separate `WebWorker` lib,
    `self` in a service worker isn't `Window`) referenced from the root `tsconfig.json`, `sw.ts`
    excluded from the app's own `tsconfig.app.json` to avoid a `lib` conflict. `lib/push.ts`'s
    `ensurePushSubscription()` is called right after `Notification.requestPermission()` resolves
    `"granted"` in `OrderStatusScreen`'s existing permission-request effect (unchanged timing — still
    fires at the `confirmed` transition) — `requestPermission()` alone doesn't subscribe anything, this
    turns a granted permission into an actual `PushSubscription` and POSTs it to the backend.
    **Removed** the old local `showNotification()` call that fired from the WS handler when the tab
    was hidden — it's now fully superseded by the real server push (which covers hidden-but-open AND
    fully-closed alike, the local call didn't), and keeping both would have double-notified. The
    on-screen `OutForDeliveryBanner` (for when the tab is actually open) is untouched — push is
    specifically the closed-app case, per the spec above.
  - **Verified live, with one real environment limitation flagged, not glossed over**: this sandbox's
    browser automation has `Notification.permission` hard-denied with no path to grant it (same
    category of limitation as the project's already-documented Stripe PCI-iframe and clipboard-write
    restrictions) — so an actual OS-level notification on a genuinely closed browser instance couldn't
    be observed directly through this tool. What *was* verified for real, not mocked:
    `send_push_to_students()` against a real, well-formed EC keypair subscription pointed at the real
    FCM endpoint (`fcm.googleapis.com`) with a bogus token correctly got a real dead-subscription
    response and cleaned up the row; the malformed-key and unreachable-host failure modes were
    reproduced for real and confirmed to no longer crash the batch (the bug above); and both real
    trigger paths — hitting the actual `POST /api/dashboard/rush-hour-alert/` HTTP endpoint, and
    driving a real order through `POST /api/orders/<id>/out-for-delivery/` — were confirmed to
    correctly invoke the full send pipeline end-to-end against that real FCM endpoint.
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
    checkout time.
  - **Public endpoint**: `GET /api/restaurants/<id>/active-deal/` — a lightweight config-style
    endpoint (mirrors `PaymentConfigView`/`PushConfigView`) so the student app can read the active
    deal without fetching the whole menu.
  - **Dashboard**: `GET/POST /api/dashboard/deals/` + `PATCH/DELETE /api/dashboard/deals/<id>/`,
    same 404-not-403 cross-restaurant scoping pattern as the existing menu-item endpoints. Create
    accepts an optional `announce: true` to push-notify students immediately, reusing
    `send_push_to_students()` and gated on `promotional_notifications` exactly like the rush-hour
    alert. **Deliberately left un-throttled** (unlike rush-hour alerts), flagged inline: a deal is
    already naturally rate-limited by the one-active-deal-at-a-time rule above.
  - **Restaurant dashboard UI**: new "Deals & Offers" section in the Manage tab (`DealForm` +
    `DealRow`) — create/edit a deal (title, discount type/value, start/end via `datetime-local`
    inputs), clear current-status label ("Active until 9pm" / "Starts…" / "Ended"), optional
    "Announce via push" checkbox on create. `OrderCard` on the Queue tab now shows a discount line
    (deal title + amount) whenever an order carries one.
  - **Student app**: active deal shown as a navy-tinted banner on `RestaurantMenuScreen` (deliberately
    not also on `RestaurantsScreen` list cards, to keep the slice bounded — flagged, not silently
    decided). `CartScreen`/`CheckoutScreen` show food subtotal struck through with the discounted
    total plus an explicit "{deal title} — €X off applied" line, kept visually separate from the
    service-fee line. A client-side `computeDiscountCents()` (`lib/money.ts`) mirrors the backend's
    `compute_discount()` for preview purposes — safe since food payment is cash/card at delivery,
    never processed by the platform (unlike the Stripe-verified service fee, which never trusts a
    client-computed amount). `OrderStatusScreen` shows the order's own frozen `deal_title`/
    `discount_amount` (never recomputed live).
  - **Verified live, end-to-end, nothing mocked**: created a real deal via the dashboard UI, placed a
    real order during its active window, confirmed the exact same discount rendered identically on
    Cart → Checkout → tracking's frozen fields → the dashboard's live-pushed Queue card through
    Accept. Confirmed an order placed outside a deal's window gets `discount_amount = 0`.

## Delivery slots (batched delivery times)

**DONE.** Restaurants define recurring daily slots; students pick "ASAP" (default) or an upcoming
slot at checkout, so a restaurant can batch e.g. all 19:00 orders onto one driver trip.

- **Model:** `DeliverySlot` (`apps/restaurants/`): restaurant FK, `time` (wall-clock, Europe/Berlin),
  `cutoff_minutes` (default 30, 0–720), `is_active`; unique per (restaurant, time). CRUD in the
  dashboard Manage tab (`DeliverySlotsSection`) via `GET/POST /api/dashboard/slots/` +
  `PATCH/DELETE /api/dashboard/slots/<id>/` (404-not-403 scoping), and in Django admin (inline on
  Restaurant + own admin).
- **Occurrences, not slots, are what students choose:** `apps/restaurants/slots.py`
  (`upcoming_slot_occurrences`, `resolve_slot_occurrence`) expands active slots into today/tomorrow
  instants (`SLOT_HORIZON_DAYS=2`) and drops any whose `scheduled_for − cutoff` has passed. DST-safe:
  each occurrence is `make_aware(combine(day, time))`, never "midnight + offset". Public
  `GET /api/restaurants/<id>/slots/`.
- **Server re-validates on placement:** the client sends `delivery_slot_id` + `scheduled_for`;
  `validate_slot_choice()` (`orders/serializers.py`) rejects another restaurant's slot, an inactive
  slot, a past-cutoff occurrence or a `scheduled_for` that isn't a real occurrence of that slot
  (generic messages, nothing to probe). Both go together or neither (ASAP).
- **Snapshot:** `Order.scheduled_for` (frozen instant) + `Order.delivery_slot` (SET_NULL, reference
  only) — editing/deleting a slot never moves a placed order.
- **Expiry decision — unchanged for scheduled orders, deliberately.** A scheduled order is still
  `placed` until the restaurant accepts it and still expires after `ORDER_EXPIRY_MINUTES`. The slot
  is about *delivery* time, not *acceptance* time: the student gets the same "restaurant confirmed"
  certainty within minutes, and a restaurant that ignores a scheduled order is just as much a
  problem as one that ignores an ASAP order (escalation applies the same way). Revisit only if
  restaurants want to accept tomorrow's orders tomorrow.
- **Surfaces:** student checkout `DeliveryTimePicker` (refreshes every 60 s, falls back to ASAP if
  the chosen occurrence disappears); tracking shows "Scheduled for Today 19:00"; dashboard Queue
  groups New/Awaiting-driver by slot (ASAP first, then chronological) with a "Scheduled · …" label on
  the card; driver app shows "Slot 19:00". Times always formatted in Europe/Berlin.
- **Tests:** `apps/orders/tests/test_delivery_slots.py` (occurrence math incl. cutoff/inactive/DST,
  placement validation, snapshot survives slot edits, expiry applies, dashboard CRUD scoping).

## Group orders (shared cart)

**DONE.** Replaces the paused design note. One host, one order, one payer; friends add their own
food to a live shared cart.

- **Flow:** on a restaurant's menu, **Order with friends** → `StartGroupSheet` (drop-off from the
  current location, optional delivery slot; the host's solo cart lines for that restaurant move in)
  → `/g/<code>`. Share via **WhatsApp** (`wa.me/?text=…`, no number) or **Copy link**. A friend opens
  `/g/<code>`; logged-out → existing `/login` with `from` → back to the group after OTP. They see a
  preview (restaurant, host name, member count, slot) and tap **Join**. Everyone adds lines, edits
  their own quantity/notes; the host can remove anyone's line. Host **Lock cart & check out** →
  `/g/<code>/checkout` (the normal `CheckoutScreen` in group mode: lines tagged by contributor,
  drop-off fixed, slot editable) → pays the service fee exactly like a solo order (Stripe or
  referral credit). Members see "Alex is checking out" while locked, then **Order placed → Track
  order** (members can't cancel the host's order). Food is still paid per person on delivery; the
  group screen shows per-person subtotals. Host can unlock or cancel.
- **Backend app `apps/groups/`:** `GroupOrder` (code, host, restaurant, drop-off, slot snapshot,
  status open/locked/checked_out/cancelled/expired, `last_activity_at`, `order` OneToOne),
  `GroupMember`, `GroupCartItem` (menu item **or** bundle). All mutations go through
  `apps/groups/services.py` (row-locked, `GroupError` → HTTP status), each bumps `last_activity_at`
  and broadcasts the full state on commit. Checkout (`finalize_checkout`) re-runs the normal
  `OrderCreateSerializer` validation on the locked lines (availability, bundle windows, restaurant
  open, slot cutoff), requires the client's line ids to match the locked cart, calls the same
  `place_order()` and links the order. `OrderItem.contributor` (SET_NULL) + `contributor_name`
  (snapshot) record whose food each line is.
- **Endpoints** (student token): `POST /api/groups/`, `GET|PATCH /api/groups/<code>/` (non-members
  get only the preview), `…/join/`, `…/leave/`, `…/items/`, `…/items/<id>/`, `…/lock/`,
  `…/unlock/`, `…/cancel/`, `…/checkout/`. WS `ws/groups/?ticket=<ticket>` (ticket from
  `POST /api/ws-tickets/groups/<code>/`, members only; was `ws/groups/<code>/<token>/` — see
  "Security hardening: tokens & realtime") — re-checked on every push, so a removed member is
  dropped (4004). Group codes are redacted in
  logs like tokens.
- **Security/limits:** codes are `secrets.token_urlsafe(9)` (72 bits). A code only lets an
  authenticated student *join*; no endpoint or WS payload ever contains a phone number (members are
  `display_name` = name or "Friend N"). Non-members get 404 on every member action.
  `GROUP_MAX_MEMBERS=10`, `GROUP_IDLE_EXPIRY_MINUTES=120` (swept in the existing scheduler thread +
  lazily on access; `expire_idle_groups` management command for cron), `GROUP_MAX_OPEN_HOSTED=3`,
  `GROUP_MAX_CART_LINES=50` (was 60; clamped to `ORDER_MAX_LINES`), `GROUP_MAX_LINE_QUANTITY=20`; throttles `group_create` 10/h,
  `group_cart` 120/min; checkout uses the normal order-placement throttle on the host. No joins
  after lock/checkout.
- **Dashboard/driver:** `OrderDashboardSerializer`/`DriverOrderSerializer` add
  `group: {member_count, host_name}` and per-item `contributor_name` → "Group order · 2 people" tag
  and "1× Pad Thai · for Sam" (dashboard strings in EN/DE/TR/AR, machine-drafted). The public
  student order endpoint only gets `is_group_order` (no contributor names).
- **Payment:** the host pays either the service fee (on delivery; friends settle up via the
  per-person subtotals) or the whole order online ("Pay now", `POST /api/groups/<code>/payment-intent/`
  priced from the locked cart, intent bound to that group). Both go through the shared
  `orders.views.place_order_with_payment`. Splitting the charge per member is still not built.
- **Tests:** `apps/groups/tests/test_group_orders.py` (lifecycle, contributor snapshot, limits,
  idle + lazy expiry, membership 404s, checkout re-validation of availability/bundle window/closed
  restaurant/slot cutoff, payment rules, WS member/non-member/bad token/removed member).
- **Open decisions:** drop-off is fixed at creation; host can remove but not edit others' lines;
  cart is read-only while locked (unlock to change); full state is re-sent on each change (small
  carts, simplest correct thing); a fee paid but rejected at final validation leaves the same
  "paid, no order" outcome — now closed: payments are only authorized, and any rejection releases
  the hold (see "Online payment (Stripe Connect)").

## Online payment (Stripe Connect)

**DONE.** "Pay now in the app" for the full order, plus the existing cash/card-on-delivery options.

- **Money flow:** restaurants get a **Stripe Connect Express** account (country DE, `card_payments`
  + `transfers`). A Pay-now order is a **destination charge** with `on_behalf_of=<restaurant acct>`
  and `transfer_data[destination]=<restaurant acct>`, `application_fee_amount` = the service fee.
  The restaurant is merchant/settlement of record for the food and receives exactly the food net;
  the platform keeps the fee minus Stripe's processing fee (on destination charges the platform pays
  it). Restaurants keep Stripe's default automatic payouts; the platform never holds food money.
- **One service fee for every method** (`SERVICE_FEE_CENTS`, default 75) — no card surcharge
  (§270a BGB). A referral credit waives it for any method: cash/card + credit → no Stripe at all;
  Pay now + credit → food only, no application fee (the platform eats Stripe's fee on that order —
  open decision). Totals < `STRIPE_MINIMUM_CHARGE_CENTS` (50) can't be paid online.
- **Authorize, then capture on acceptance** — every PaymentIntent (fee-only and Pay now) is
  `capture_method=manual`. `Order.payment_status`: `authorized → capture_pending → captured |
  capture_failed`, `authorized → cancel_pending → cancelled | cancel_failed`, `not_applicable` (no
  Stripe). `_apply_transition` writes the `*_pending` state in the transition's transaction;
  `transition_order_status` then calls Stripe after commit (`_attempt_capture` on placed→confirmed,
  `_attempt_cancel_authorization` on refused/cancelled/expired). Outcomes are conditional updates (a
  late failure never overwrites a success), logged at ERROR on failure, filterable in admin, and
  pushed over WS (`order.status_changed` now carries `payment_status` + `amount_to_collect`). Capture
  is idempotency-keyed and re-reads the intent on error (a capture that actually succeeded is
  recorded as such); a release of an already-cancelled intent counts as success.
- **Capture failure (decided):** the order **stays confirmed**, flagged `capture_failed`; dashboard
  card shows a red "Online payment failed — collect €X at the door", driver app "Payment failed —
  collect €X", `amount_to_collect` = food net; the platform loses that fee. Admin action **Retry
  capture** only while still `confirmed` (once out for delivery the driver may be collecting cash —
  a late capture could double-charge).
- **Refunds:** pre-capture there's nothing to refund (release instead). Legacy orders (fee charged at
  placement; migration `orders/0015` backfills them to `captured`) still auto-refund on refusal.
  Admin action **Refund captured payment** → `stripe.Refund` with `reverse_transfer=True,
  refund_application_fee=True` for Connect charges.
- **Verification + the "paid but no order" gap closed:** `apps/payments/models.PaymentAttempt`
  records every intent the server creates (student, restaurant, group, kind, amounts, destination).
  `apps/payments/checkout.py`: `start_payment` prices server-side (`totals.price_cart`: live
  sellables + active deal — the same numbers `place_order` snapshots) → `resolve_payment` at
  placement re-prices and checks the attempt (this student, unused, same kind/restaurant/group,
  same amount) and Stripe's copy (`stripe_client.verify_authorized_intent`: `requires_capture`,
  manual, amount, currency, destination == on_behalf_of == restaurant, application fee; fee-only must
  have no destination). `place_order` claims the attempt (`open → used`) in its own transaction.
  **Every failure after authorization releases it** (`release_unused_authorization`: invalid cart,
  mismatch, price changed, credit race, charges disabled, any exception in order creation) — except
  a replay/IntegrityError race (the intent belongs to the order that used it). A sweep
  (`release_abandoned_authorizations`, scheduler thread + management command) releases attempts
  still open after `PAYMENT_ABANDONED_AUTH_MINUTES` (15).
- **Gating:** "Pay now" only when `Restaurant.accepts_online_payment` (`stripe_account_id` +
  `stripe_charges_enabled`); public restaurant serializers expose just that boolean. Re-checked at
  intent creation and placement.
- **Onboarding (dashboard Manage → "Online payments"):** `GET /api/dashboard/payments/`,
  `POST …/onboarding-link/` (creates the Express account if missing — idempotency key
  `cubeats-connect-account-<id>` — then an Account Link returning to
  `DASHBOARD_APP_BASE_URL/manage?stripe=return|refresh`), `POST …/refresh/`, `POST …/login-link/`
  (Express dashboard for payouts). Restaurant token only, always `request.user`. EN/DE/TR/AR.
- **Webhook** `POST /api/payments/webhook/` (plain Django view, raw body): signature verified with
  `STRIPE_WEBHOOK_SECRET` and/or `STRIPE_CONNECT_WEBHOOK_SECRET`; **fails closed** (no usable secret,
  placeholder, missing/wrong/stale signature, malformed → 400). Idempotent via
  `ProcessedStripeEvent` (recorded in the handler's transaction). Handles `account.updated` (flags),
  `payment_intent.succeeded` (reconcile a stuck capture → captured; after a recorded failure → `capture_review`, see "Security hardening: payments & order input"), `payment_intent.canceled`
  (stuck release → cancelled; an authorization cancelled at Stripe while capture was expected →
  `capture_failed`).
- **Report:** `online` is its own row with `collected_on_delivery=false`; an online order whose
  capture failed is grouped as `online_capture_failed` (collected at the door).
- **Stripe client safety:** key read at call time; blank/placeholder key → the module's own error
  *without* a network call. `manage.py test` forces a placeholder key and blank webhook secrets.
- **Tests:** `apps/payments/tests/` (64): an in-memory fake of the SDK's class methods
  (`fake_stripe.py`) so stripe_client/checkout/services/views run for real. Covers verification
  mismatches, capture on accept (once), release on refuse/cancel/expire, capture/release failure,
  creation-failure releases, sweep, credit interaction, identical fee, report rows, group pay-now,
  webhook signatures/fail-closed/idempotency, onboarding endpoints/scoping.
- **Verified live** (127.0.0.1, own DB, only the Stripe SDK calls stubbed in-process by a launcher
  outside the repo): onboarding → refresh → `accepts_online_payment`; Pay-now intent priced €17.75
  (€17.00 + €0.75), order placed, replay rejected, accept → captured, refuse → hold released, webhook
  400 without secret; dashboard card (all states, DE/AR RTL), PAID / capture-failed cards (capture
  failure simulated in DB), report rows, driver app, student checkout both modes (breakdown + seller
  copy), tracking copy, `source=wa` through a real UI order, admin filters/actions. **Not exercised
  against real Stripe:** Express onboarding, Stripe.js confirmation (PCI iframe + placeholder keys),
  real capture/cancel/refund/transfer, real webhook delivery — see HANDOFF §7 test plan.
- **Open decisions:** default payment choice is still cash (Pay now listed first); platform absorbs
  Stripe's fee on credit-covered Pay-now orders; capture failure loses the fee; per-member split
  payment for groups not built; ESP32/printer stays in the backlog.

## Security hardening: student auth/SMS/push

**DONE** (security-audit follow-up; findings H2, L1, M9, H4, H1, L4, L3, M7). Tests:
`apps/students/tests_security.py`, `apps/restaurants/tests_security.py` (Twilio + webpush always
mocked). Settings live in one delimited block at the end of `config/settings.py`.

- **SMS pumping / toll fraud (H2).** `apps/students/phones.py` (`phonenumbers` = libphonenumber) is
  the one normalizer for every SMS destination: valid number → region in the allowlist → type
  MOBILE/FIXED_LINE_OR_MOBILE (premium-rate, shared-cost, toll-free, landline, VoIP… rejected) →
  canonical E.164. National input ("0151 …", "0049 …") is parsed as the first allowed region. An
  empty allowlist fails closed. `OtpPhoneNumberField` runs it in both OTP serializers, so the
  Twilio call **and** `Student.get_or_create` only ever see E.164 → format variants can't create
  duplicate Students any more. Throttles (all keyed on the normalized number / client IP):
  `otp_request` 3/h per phone, `otp_request_ip` 10/h (`OTP_IP_RATE`), then a **global daily cap**
  (`OTP_DAILY_GLOBAL_CAP`, default 500/local day, Redis `add`+`incr`) that returns **503** "SMS
  login is temporarily unavailable" once used up **or if Redis is down** (fail closed, logged at
  ERROR). Rejected input never consumes the global budget. Settings: `OTP_ALLOWED_COUNTRY_CODES`
  (default `DE`), `TRUSTED_PROXY_COUNT` → `REST_FRAMEWORK["NUM_PROXIES"]` (default 0 = REMOTE_ADDR;
  without it DRF keyed "IP" on the whole client-supplied `X-Forwarded-For`, trivially spoofable).
  **Must be set to the real proxy depth when deployed behind a load balancer**, or every student
  shares the LB's IP bucket.
- **Existing duplicates:** `python manage.py report_duplicate_students [--fail-on-findings]` lists
  Students whose phones normalize to the same E.164, rows not stored canonically, and rows that no
  longer validate (can't log in). **Report only, never merges** — choosing which row keeps
  orders/referrals/credits is a per-case founder decision. After a manual merge, set the survivor's
  `phone_number` to the printed canonical form.
- **verify-otp throttle (L1):** `otp_verify` 10/h per normalized phone + `otp_verify_ip` 10/h per
  IP (`OTP_VERIFY_RATE`, `OTP_VERIFY_IP_RATE`). Twilio 404 on a check (no pending verification —
  expired/used up) is now "Invalid or expired code" (400) instead of a 502.
- **Error leakage (M9):** OTP views log `OtpError` server-side and return fixed generic messages;
  Twilio's text (API URL + Verify service SID) never reaches the client. `otp_client` now also
  wraps the base `TwilioException` (missing credentials used to escape as a raw 500).
- **Sessions (H4):** `StudentSession` stores only `token_hash` = SHA-256 of the canonical UUID
  string (unsalted is right here: 122-bit random input, and lookup stays one indexed equality). The
  raw token exists only as the transient `.token` on the instance `create()` returns (so
  `StudentSession.objects.create(student=s).token` in test helpers still works). Wire format is
  unchanged (UUID4), so the group WS URL and `RedactTokensFilter` are untouched. Sliding expiry:
  `expires_at = last use + STUDENT_SESSION_TTL_DAYS` (30); `last_used_at`/`expires_at` written at
  most once per `STUDENT_SESSION_TOUCH_INTERVAL_SECONDS` (3600) via `queryset.update()`.
  `StudentSession.get_active(raw)` is the single lookup (malformed/unknown/expired → None; expired
  rows deleted on sight; a student's expired rows also purged at each verify) used by
  `StudentTokenAuthentication` **and** `apps/groups/consumers.py` (lookup adapted, WS protocol
  unchanged). `StudentTokenAuthentication.authenticate_header` → bad/expired token (and no token on
  student views) is now **401**, not 403. `POST /api/auth/logout/` deletes this device's session
  (204; again → 401). Migration `students/0009_studentsession_hashed_token_and_expiry` hashes
  existing tokens in place and gives them a fresh full TTL, so current logins survive; it's
  irreversible by nature (rollback = everyone logs in again). Admin shows created/last-used/expiry
  only — revoke a device by deleting its row. Frontend: `AuthContext.logout` clears local state
  then calls the endpoint best-effort; `lib/api.ts` `setUnauthorizedHandler` drops the login on any
  401 *for the token currently stored* (a late 401 for an old token can't log out a new session),
  and `RequireAuth` bounces to `/login`. `OtpLogin`'s client check is now a loose shape check — the
  server's normalization is authoritative and its 400 text is shown.
- **Push SSRF (H1):** `apps/students/push_endpoints.py` — https only, no userinfo, port 443 only,
  no IP literals, strict hostname charset, host must match `PUSH_ENDPOINT_ALLOWED_HOSTS` (exact, or
  `*.suffix` = strict subdomains): FCM, `*.push.services.mozilla.com`, `*.notify.windows.com`,
  `web.push.apple.com`, `*.push.apple.com`. Enforced at subscribe (400) **and** re-checked in
  `push.py` right before each send — non-conforming stored rows are deleted, never contacted.
  `webpush(timeout=10)`. `PUSH_MAX_SUBSCRIPTIONS_PER_STUDENT` (5): newest kept, oldest evicted (not
  rejected — reinstalling leaves stale rows through no fault of the student). Residual, flagged:
  `requests` follows redirects from the (allowlisted) push service.
- **Android backup (L4):** `allowBackup="false"` — the WebView's localStorage holds the bearer token.
- **Restaurant `alert_phone` (L3):** `DashboardAlertSettingsSerializer` and `Restaurant.clean()`
  (admin path) run `normalize_alert_phone` (same rules, international "+" format required,
  `ALERT_PHONE_ALLOWED_COUNTRY_CODES`, default = OTP list). No model/migration change. Also
  re-checked at send time (`escalate_unaccepted_orders` skips and logs a number that no longer
  passes), so rows saved before this change can't be SMS'd if they don't validate.
- **Happy Hour announcement limit (M7):** `apps/restaurants/announcements.py` — at most
  `DEAL_ANNOUNCEMENTS_PER_DAY` (2) announcement pushes per restaurant per rolling 24h, timestamps
  in the cache (no migration), fails closed. Over the limit the deal still saves; response has
  `announced_to: 0`, `announcement_skipped: true`, `announcement_limit_per_day`,
  `announcement_skipped_reason`; `DealForm` shows a localized alert (`dealForm.announceSkipped`,
  EN/DE/TR/AR, machine-drafted). Supersedes the earlier "deliberately NOT throttled" decision.
- **Open decisions:** per-IP 10/h vs campus NAT (raise `OTP_IP_RATE` if real students hit it);
  global cap value (500/day ≫ pilot needs; lower it while the Twilio balance is small); national
  numbers accepted for OTP but `+` required for `alert_phone`; no absolute session lifetime (only
  sliding idle expiry); no "log out all devices" UI; duplicates are reported, not merged.

## Security hardening: tokens & realtime

**DONE.** Fixes from a security audit (C1, C2, M5, M6, H4 restaurant/driver part, L2, L5). Old
entries in this file that describe tokens in WebSocket URLs, `/login/<token>` links or a
copyable driver token in the roster are historical.

- **Order detail (C1).** `GET /api/orders/<id>/` needs a student token. It returns the order only
  to its student or to a current member of the group order it came from
  (`apps/orders/access.py` — one rule shared by the view, the ticket endpoint and the consumer).
  Anyone else gets 404, missing/invalid token 401. The student app sends its token.
- **WebSocket tickets (C2, M5).** No credential is ever in a WS URL. Clients `POST` with their
  normal bearer token to get `{ticket, expires_in}`, then connect with `?ticket=`:
  `ws-tickets/restaurant/` → `/ws/restaurant/`, `ws-tickets/driver/` → `/ws/driver/`,
  `ws-tickets/orders/<id>/` → `/ws/orders/<id>/` (owner or group member, else 404),
  `ws-tickets/groups/<code>/` → `/ws/groups/` (members only; the code left the path too).
  `apps/realtime/tickets.py`: Django `TimestampSigner` (own salt), lifetime
  `WS_TICKET_MAX_AGE_SECONDS` (default 30, hard cap 60), single use via a random nonce in the
  cache that redemption atomically deletes (`cache.delete` → one Redis DEL), bound to socket
  kind + principal + resource + credential (keyed fingerprint of the token hash, or the student
  session id). A ticket minted before a token regeneration is refused. Throttle `ws_ticket`
  60/min per principal (keyed on type + pk). **Query param, not first-message auth**: the
  handshake is refused before `accept()` (no unauthenticated socket is held open, no
  pending-auth state per consumer), OriginValidator and the ticket compose as plain layers, and
  a leaked ticket is worthless (used/expired; Daphne logs the path without the query string,
  and `RedactTokensFilter` scrubs `ticket=` anyway). Old token-in-path routes are removed.
  Frontends fetch a fresh ticket on **every** connect and reconnect (`lib/ws.ts` in each app).
- **Close codes.** Handshake refusals look like 1006 to browsers; clients just retry with a new
  ticket (a 401/404 from the ticket endpoint then stops them). After accept: **4401** =
  credential revoked → the dashboard/driver app log out with "This link is no longer valid",
  the student app logs out. **4004** = no longer allowed for this resource, e.g. a removed
  group member → stop.
- **Revocation (H4).** `apps/realtime/consumers.TicketAuthConsumer` (base of all four
  consumers) re-checks its principal every `WS_AUTH_RECHECK_SECONDS` (default 30) and on an
  `auth.revoked` channel event. That event is sent after commit by
  `apps/realtime/revocation.py` on `Restaurant.regenerate_dashboard_token()`,
  `Driver.regenerate_token()`, any save of an inactive driver, and driver deletion. The
  consumer doesn't trust the event: it re-checks (credential fingerprint compared with
  `hmac.compare_digest`), so sockets opened with the *new* token stay up. Group sockets also
  re-check on every push.
- **Hashed tokens (H4).** `Restaurant.dashboard_token_hash` / `Driver.token_hash` = SHA-256 of
  the UUID token, normalised (`apps/restaurants/tokens.py`: any UUID spelling → canonical form,
  so legacy links pasted in upper case still work). Lookup is a unique-index match on the hash
  (no per-row comparison, so no timing side channel). Plain SHA-256 is enough because tokens are
  122-bit random values, not passwords. Migration `restaurants/0015` hashes existing tokens in
  place, so **existing links keep working**. Its reverse issues fresh tokens. The raw token
  exists only transiently on the instance (`restaurant.dashboard_token` / `driver.token`, `None`
  when loaded from the DB) right after creation/regeneration.
- **Self-service rotation.** `POST /api/dashboard/regenerate-link/` → `{token, login_url}`. The
  old token dies at once and other devices get 4401. The calling tab swaps to the new token
  (dashboard `AuthContext.rotateToken` waits for the in-flight rotation before treating a 4401
  as a logout). Manage tab → **Dashboard link** card, with a confirm step, shows the new link
  once. Drivers: the roster (`GET /api/dashboard/drivers/`) no longer has tokens. Create and
  `POST /api/dashboard/drivers/<id>/regenerate-link/` return `{…, token, login_url}` once, shown
  in `OneTimeLinkCard` (copy / WhatsApp / done). Each row has **Regenerate & share link** with a
  confirm step. Django admin shows the link once as a message on restaurant/driver creation and
  in the regenerate actions; it no longer has token columns. `python manage.py issue_login_link
  --restaurant <id|slug> | --driver <id>` prints a fresh link (dev/ops).
- **Magic links (M5).** `<app>/login#t=<token>`. The fragment never reaches a server. Login
  screens read it, `history.replaceState` it away, then log in. Legacy `/login/<token>` links
  (already sent to restaurants) still work: the route rewrites the URL to `/login` immediately
  and logs in from memory. Link base URLs come from `DASHBOARD_APP_BASE_URL` /
  `DRIVER_APP_BASE_URL`.
- **Origin check (M6).** `config/asgi.py` wraps the WS router in channels' `OriginValidator`
  with `WS_ALLOWED_ORIGINS`: by default CORS origins plus `capacitor://localhost` (iOS),
  `https://localhost` (Android, Capacitor ≥ 6 default scheme; the app is on Capacitor 8). A
  missing Origin is refused too. Production check `cubeats.E014` rejects plain-http/localhost
  entries (other than the two native origins); `cubeats.E015` requires an https
  `DRIVER_APP_BASE_URL`. Escalation SMS re-validates `alert_phone` at send time.
- **401 not 403 (L2).** All three auth classes implement `authenticate_header` → invalid or
  missing token = 401 + `WWW-Authenticate: Bearer`. Frontends log out on 401 only; 403 now means
  "not allowed".
- **Log filter.** `config/logging_filters.RedactTokensFilter` also redacts tuple `record.args`
  (previously only `msg`/dict args) and `ticket=`/`token=` query values.
- **Leaflet HTML (L5).** `DriversMap.tsx` (dashboard) and `CampusMap.tsx` (student) build
  `divIcon`s from DOM nodes (`textContent`, `style.setProperty`). Colours must match
  `/^#[0-9a-fA-F]{3,8}$/`, otherwise Navy is used.
- **Settings** (one delimited block at the end of `config/settings.py`): `WS_TICKET_MAX_AGE_SECONDS`,
  `WS_AUTH_RECHECK_SECONDS`, `ws_ticket` throttle rate, `WS_ALLOWED_ORIGINS`, `DRIVER_APP_BASE_URL`.
- **Tests:** `apps/realtime/tests/test_security.py` (39), plus the rewritten group WS tests.
  - Order detail: 401 without a token, 404 for another student, 200 for the owner and a group
    member.
  - Every WS type: valid ticket accepted; reused, missing, garbage, expired, wrong kind,
    wrong resource or other-principal ticket rejected (other principals get no ticket);
    old routes gone; a ticket minted before a regeneration is refused.
  - Origins: evil or missing Origin rejected; all four allowed origins accepted (through the
    real `config.asgi.application`).
  - Revocation: driver deactivate, regenerate and delete, and restaurant regenerate, each gives
    old token 401 plus a live socket closed with 4401, and the new token works; the periodic
    re-check closes without any event; student logout closes the order socket; a removed member
    gets 4004.
  - Hashed storage and UUID-spelling normalisation; the legacy-token migration via
    `MigrationExecutor`; the roster has no tokens; scoping.
  - Log filter: tuple args, dict args and tickets.
- **Verified live** (127.0.0.1, own DB/Redis, headless Chrome):
  - Logins: the dashboard via `#t=` and the driver via legacy `/login/<token>` both end on a
    clean URL with no token in history.
  - Sockets: all app sockets were `?ticket=` only; no token appeared in the server log.
  - Live updates: a placed order appeared live on the dashboard queue; accept and dispatch
    reached student tracking and the driver app live; driver GPS frames reached the student and
    the dashboard. An evil Origin was rejected.
  - Revocation: regenerating the driver's link logged the open driver app out with the message.
    Regenerating the dashboard link from the UI logged out the other device while the rotating
    tab stayed live and still received new orders.
- **Open decisions:**
  - Student sessions aren't broadcast-revoked; the periodic re-check (≤ 30 s) closes them. It
    honours `StudentSession.expires_at` if that field exists.
  - The admin shows a new link through Django's message storage (one request).
  - A legacy `/login/<token>` still reaches the static host's access log on first open. Only
    rotating old links removes that exposure; restaurants can now do it themselves.
  - Dashboards open two restaurant sockets per tab (Queue + escalation), as before.

## Security hardening: payments & order input

**DONE** (audit findings H3, L6, M1, M3, M9 + an adversarial review of the Connect code). Base:
`4fc02b0`.

- **PaymentIntent creation (H3, card testing):** both intent endpoints (`payments/create-intent/`,
  `groups/<code>/payment-intent/`) are student-token only and throttled per student
  (`payment_intent`, `PAYMENT_INTENT_RATE_STUDENT`, default 10/h) **and** per IP
  (`payment_intent_ip`, `PAYMENT_INTENT_RATE_IP`, 60/h — campus NAT; `apps/payments/throttling.py`,
  keyed on `REMOTE_ADDR` unless `NUM_PROXIES` is set, so a spoofed `X-Forwarded-For` can't dodge it).
  Metadata: `cubeats_student_id`, `cubeats_restaurant_id`, `cubeats_kind`, `cubeats_group_id`, and for
  Pay now `cubeats_cart` (16-hex order-independent fingerprint of the priced lines). Placement
  checks the PaymentAttempt (this student, kind, restaurant, group, server-recomputed amount) **and**
  Stripe's copy, now including `metadata.cubeats_student_id == request.user`. Radar rules → HANDOFF §7.
- **Double submit (L6):** a resubmit of a PaymentIntent that already became *this student's* order
  returns that order (200, idempotent); a lost race (attempt already claimed / unique
  `stripe_payment_reference`) → the winning order for the same student, else a clean 409
  `payment_not_open`; someone else's used intent → 409. Idempotency keys on every mutating Stripe
  call: create (`cubeats-pi-<student>-<uuid>` per checkout attempt), capture (`capture-<pi>`; admin
  retry gets a fresh key since Stripe replays a key's first result incl. errors for 24 h), cancel
  (`cancel-<pi>`), refund (`refund-<pi>`; admin refund a fresh key).
- **Order input bounds (M1):** settings `ORDER_MAX_LINES=50`, `ORDER_MAX_LINE_QUANTITY=20`, notes
  ≤ 200, `custom_address` ≤ 255, `payment_intent_id` ≤ 255, ids 1…2⁶³−1, lat/lng finite and within
  ±90/±180 (`serializers.validate_coordinates` — `"NaN"` used to slip past the geofence). Applied to
  `OrderItemInputSerializer` (solo orders, Pay-now intent carts, group create/add), the group line
  PATCH and checkout serializers. `GROUP_MAX_CART_LINES`/`GROUP_MAX_LINE_QUANTITY` are clamped to the
  order bounds (default 50/20, was 60) so a locked cart always passes checkout. All validation runs
  before the Pay-now intent is created; at placement every failure releases the authorization, and
  `orders.views.releasing_on_error` wraps solo + group placement so **any unexpected exception**
  (pricing, verification, DB) also releases the hold before the 500.
- **Referral farming (M3):** the reward (+1 credit each) is granted when the referee's first order
  reaches `delivered` (in `_apply_transition`, `Referral` row-locked, `reward_granted` once), not at
  placement. New `Order.referral_credit_used`; a consumed credit is restored (+1, exactly once — a
  terminal status is reached once) when that order ends refused/cancelled/expired. Pay now + credit:
  no application fee; cancel → hold released **and** credit restored. Migration `orders/0016`
  (field + `capture_review` choice + backfill of still-`placed` 0-fee orders).
- **No provider text in responses (M9):** every `stripe_client` exception message is our own fixed
  text; Stripe's message is on `.provider_message` (logged at WARNING, stored in the admin-only
  `payment_failure_reason`). Checkout errors carry a stable `code` (`payment_provider_error`,
  `payment_not_found`, `payment_not_open`, `payment_mismatch`, `total_changed`,
  `payment_not_confirmed`, `payment_already_used`, `online_payment_unavailable`, `amount_too_small`,
  `credit_covers_fee`, `credit_race`, `payment_required`); dashboard Connect errors →
  `payment_provider_error`/`not_connected`.
- **Connect review fixes:** late `payment_intent.succeeded` after a recorded `capture_failed` no
  longer flips to `captured` (the restaurant was told to collect at the door → possible double
  collection) — it becomes **`capture_review`**: door collection stands (`amount_to_collect` = food
  net, report row `online_capture_failed`), ERROR log, dashboard red "went through late — still
  collect; CUB Eats will refund", driver "Payment failed — collect", student copy; admin refunds via
  "Refund captured payment" (now allowed for `capture_review`). `payment_intent.*` events delivered in
  a connected account's context are ignored; `account.updated` only for a known restaurant account,
  ignored if `event.account` ≠ the object's id, and flags are **re-read from Stripe** (when a real key
  is configured) so an out-of-order event can't resurrect stale flags. A crashing handler → bare 500
  (no error text; idempotency row rolled back, so Stripe's retry reprocesses). Admin money actions
  are permission-gated (retry capture: `change_order`; refund: superuser only — previously any
  view-only staff could run them).
- **Reviewed, no change needed:** signature verification fails closed and is constant-time (SDK),
  300 s tolerance, replay → `ProcessedStripeEvent`; connected-account id is never taken from the
  client; onboarding/login links act on `request.user` only; return/refresh URLs come from
  `DASHBOARD_APP_BASE_URL` (no open redirect); price changes between intent and placement →
  re-priced, mismatch → released + 402 `total_changed`; client secrets are only returned, never
  logged.
- **Frontends:** student `ApiError.code` + `friendlyCheckoutError` (429/502/400/409/`total_changed`
  copy, nested DRF errors flattened); `capture_review` handled in all three apps (dashboard string
  EN/DE/TR/AR, machine-drafted).
- **Tests:** `apps/payments/tests/test_security_hardening.py` (42): anon → 401/403, per-student and
  per-IP 429 (XFF spoof), group throttle, metadata/fingerprint, Stripe-side student binding, other
  student's intent untouched, idempotency keys, double submit (IntegrityError race → 200 same order,
  claimed attempt → 409), every M1 bound → 400 on solo/intent/group paths with the hold released,
  raw `NaN` JSON, crashes in pricing/verification/order creation release the hold, referral
  cancel/refuse/expire → no credits, delivered → +1/+1 once, credit restored ×3 + Pay-now credit,
  no provider text (create/verify/Connect/capture), webhook capture_review / connected-context /
  account.updated re-read + mismatch / crash-retry / malformed, admin action permissions.
- **Open decisions:** per-IP rate 60/h is a guess for campus NAT; `capture_review` is resolved by a
  manual admin refund (no automatic refund); other student's intent stays 402 (not 400) for
  consistency with the existing payment errors; an idempotent resubmit returns 200 (not 201).

## Founder metrics dashboard

**DONE.** "Is the pilot working?" — a staff-only page **inside Django admin** (admin index →
**Founder metrics → Founder metrics dashboard**, URL `<admin>/metrics/foundermetrics/`). New app
`apps/metrics/`: `metrics.py` (all numbers), `charts.py` (server-rendered SVG), `admin.py` (views +
CSV), `templates/admin/metrics/dashboard.html` (extends `admin/base_site.html`), tests in
`tests/test_dashboard.py` (23).

- **Auth — nothing new.** `FounderMetrics` is a **proxy of Order** (no table; migration
  `metrics/0001_initial` only creates the content type + a single `view_foundermetrics`
  permission). Its `ModelAdmin.get_urls()` replaces the changelist with the dashboard and adds
  `export.csv`, both wrapped in `admin_site.admin_view` → anonymous and non-staff users are
  redirected to the admin login; staff additionally need `metrics.view_foundermetrics`
  (superusers implicit) → otherwise 403. Deny by default: a staff account set up to edit restaurants
  can't see platform money. No add/change/delete. No DRF endpoint, no change to `config/urls.py` —
  the page lives wherever `admin.site` is mounted (works unchanged with `ADMIN_URL`/django-axes).
- **Period:** `?days=7|30|90` (default 30, ending today) or `?start=YYYY-MM-DD&end=YYYY-MM-DD`
  (inclusive, max 366 days). Invalid input falls back to 30 days with a visible warning (internal
  page — no 400). **Same rules as the end-of-day report:** an order belongs to the Europe/Berlin day
  of `placed_at` (local-midnight bounds via `reports.day_bounds`, DST-correct); food money = food net
  of **delivered** orders via `totals.with_totals()`.
- **Sections:** overview tiles; **orders per day** (placed vs delivered, delivered counted on its
  placed day) as an inline SVG line chart — no JS/CDN, works under any CSP, native `<title>` hover
  per day, direct end labels + legend, light/dark series steps, and a "Table view"; **per
  restaurant** (every restaurant, zeros included): orders, delivered, refused/cancelled/expired
  rates (share of placed), **median** accept (placed→confirmed) and delivery (placed→delivered)
  time via Postgres `percentile_cont` (`metrics.Median`), GMV, Pay-now share, escalation SMS count;
  **funnel by source** (`source="wa"` vs other, delivered and delivery rate, per restaurant + total);
  **students:** active (placed ≥1 order in period), new (first-ever order in period) vs returning,
  repeat rate (≥2 delivered / ≥1 delivered); **retention cohorts** by Mon–Sun week of the first-ever
  order: share who placed another order (any outcome) within 14 days, flagged "still maturing" until
  the window has closed for the whole week; **group orders** (orders linked to a `GroupOrder`, avg
  members incl. host, share; plus group sessions started in period by outcome); **slots** (scheduled
  vs ASAP); **money** and **health** (below). "Students" = `Order.student` (the payer / group host).
- **Money** (orders placed in period): service-fee revenue = Σ `service_fee_amount` with
  `payment_status=captured` and refund not succeeded; refunded fees; **estimated Stripe fees** =
  Σ round(`online_amount` × 1.5 % + €0.25, 2) over captured charges (Stripe's standard EEA-card
  price; the platform pays it on fee-only charges *and* on Pay-now destination charges; refunds
  don't return it; constants `STRIPE_FEE_PERCENT`/`STRIPE_FEE_FIXED` in `metrics.py`; real fees
  aren't stored — check the Stripe dashboard; Connect account/payout fees not included); revenue
  after fees; Pay-now volume captured (and its food part); referral credits consumed (= orders with
  `service_fee_amount=0`) × `SERVICE_FEE_CENTS`; capture failed, holds released, release failed,
  refund failed; `PaymentAttempt`s created in period that were released (abandoned) / release failed.
- **Health — right now (not period-bound):** stuck orders (`placed` > 5 min, `confirmed` > 60 min,
  `out_for_delivery` > 60 min, measured from entering that status; overridable via optional settings
  `METRICS_STUCK_PLACED_MINUTES` / `…_CONFIRMED_…` / `…_OUT_FOR_DELIVERY_…`); payment problems
  (capture/release failed, refund failed, or a `*_pending` older than 5 min) with links to the
  order's admin page; count of `PaymentAttempt`s whose release failed (a hold may still sit on a
  card); restaurants whose Stripe onboarding is incomplete (no account → "Not started"; else which of
  details/charges/payouts is missing). Lists capped at 50 rows with the full count shown.
  `capture_failed` is terminal in the data model, so those rows stay listed until handled — open
  decision whether to age them out.
- **CSV export** ("Download CSV", same period): one row per restaurant — period, restaurant name and
  the numeric columns (`metrics.RESTAURANT_COLUMNS`); rates as 0–1 fractions, durations in seconds,
  blank = not applicable. **No PII** (no student, phone, address or order number). Names starting
  with `= + - @` / tab / CR are prefixed with `'` (CSV/formula injection). `Cache-Control: no-store`.
- **Performance:** every section is a handful of grouped aggregates (GROUP BY / `FILTER` /
  correlated subqueries), no per-order Python loops. Live: 400 seeded orders → page in ~35 ms.
  **No index added** — Order already has FK indexes; add `Index(fields=["placed_at"])` on Order if it
  ever gets slow at real scale.
- **Tests** (`apps/metrics/tests/test_dashboard.py`): hand-computed fixture table in the module
  docstring (3 restaurants, 6 students, every status, cash/card/online, deal discount, credit,
  WhatsApp source, a group order of 3, a slot order, captured/refunded/refund-failed/
  capture-failed payments, payment attempts, health rows); overview, daily series, new/returning,
  repeat, retention + maturing, per-restaurant incl. medians and an all-zero restaurant, groups,
  slots, money incl. the Stripe estimate, health + threshold override; Berlin boundary (23:30 Sunday
  in, 00:30 Monday = 22:30 UTC Sunday out); period parsing/fallbacks; access (anonymous → login,
  non-staff even with the permission → login, staff without permission → 403, staff with it /
  superuser → 200, linked from admin index); CSV content type, filename, values, formula escaping,
  no PII.
- **Verified live** (127.0.0.1:8121, own DB `cubeats_feat_metrics`, superuser created there): seeded
  400 orders over 95 days through `place_order`; anonymous GET → 302 to admin login; logged in via
  the real admin login form; admin index links the page; 7/30/90/custom periods all 200 in
  ~30–40 ms; CSV downloaded with the right headers; screenshot checked (chart, tables, health lists).
- **Open decisions:** active students count payers only (group members who only added food aren't
  counted); "came back" counts any later order, even one that was refused; the Stripe-fee constants
  are a guess at the card mix (premium/non-EEA cards cost more); `capture_failed` rows never leave
  the health list; no founder-facing alerting (e-mail/SMS) — the page has to be opened.

## Student app error boundaries

**DONE.** A render error anywhere (e.g. inside the Stripe Payment Element) used to blank the whole
app. The app uses `<BrowserRouter>`, not a data router, so there is no route `errorElement`; the
boundaries below are the whole safety net.

- **`components/ErrorBoundary.tsx`**: own ~40-line class component (no `react-error-boundary`
  dependency) with a `fallback({ error, reset })` render prop. `reset` re-keys the children, so
  "Try again" is a real re-mount, not a re-render.
- **Top level (`main.tsx`)**: wraps everything, including the providers and router, so the
  fallback (`AppCrashFallback`) navigates with `window.location`. The cart is in localStorage and
  survives. It shows a short apology, **Try again** and **Go to restaurants**, plus **View my orders**
  on `/checkout`, `/g/:code/checkout`, `/orders/*` and `/history`. If the error is a failed
  lazy-chunk load (`isChunkLoadError`, i.e. a stale tab after a deploy) or the device is offline,
  it shows **Reload** instead. The error text and stack are never shown to the user.
- **Payment step (`CheckoutScreen`)**: a scoped boundary around `<Elements>` only. Its fallback
  (`PaymentFormFallback`) says "Payment form failed to load" and offers **Try again** and, on
  Pay now, **Pay on delivery instead**. Retry swaps in a fresh `loadStripe()` promise (stripe-js
  clears a failed load, so Stripe.js really is re-fetched) and bumps `paymentAttempt`, which re-keys
  the boundary so Elements and PaymentElement re-mount. The cart and the intent are untouched.
  `StripeLoadGuard` re-throws a rejected `loadStripe()` (blocked or offline Stripe.js) into this
  boundary. Without it, react-stripe-js swallows the rejection and the form just stays blank.
  `PaymentStep` itself is unchanged. Its PaymentElement `onLoadError` could also feed this later.
- **`lib/clientErrors.ts`**: `installGlobalErrorHandlers()` (`window` `error`,
  `unhandledrejection` and `vite:preloadError`) and both boundaries call `reportClientError()`.
  This is **log-only**: `console.error` in dev, nothing in prod. There is a TODO to wire in a real
  reporting backend later, without tokens or phone numbers in the payload.
- **Dev test hook**: add `?devCrash=app` (any route) or `?devCrash=payment` (checkout payment step)
  to the URL. `lib/devCrash.ts` keeps throwing until a boundary has committed its fallback, and is
  disarmed after that, so retry visibly recovers. It is gated on `import.meta.env.DEV`. The
  production bundle was grep-verified to contain no trace of it.
- **Verified live** (Vite dev on 127.0.0.1:5331, headless Chrome over CDP, backend API mocked at
  the network layer):
  - Both fallbacks rendered and "Try again" recovered.
  - The checkout-route crash showed **View my orders**, which went to `/history`.
  - With js.stripe.com blocked, the inline payment fallback appeared while the checkout and the
    cart line stayed on screen. Allowing Stripe and tapping Try again re-fetched Stripe.js and
    mounted a fresh Payment Element iframe.
  - "Pay on delivery instead" switched Pay now to Cash, got a new fee intent and mounted a fresh
    Element.
  - The cart was intact in localStorage throughout.

## Security hardening: settings, uploads, privacy

**DONE** (from the security audit: H5, M2, M4, M8, L7, L8). New cross-cutting app **`apps/core`**
(checks, DRF permission/throttles, pagination, image sanitizing, privacy helpers, health view, purge
command). Production steps live in HANDOFF §9 "Production checklist"; data inventory in
`PRIVACY_NOTES.md`.

- **Fail-closed settings.** `DJANGO_DEBUG` defaults to False; `DJANGO_SECRET_KEY` has no default
  (clear `ImproperlyConfigured` at startup). `.env.example` carries explicit dev-only values.
  `settings.DEBUG_CONFIGURED` keeps the env value because the test runner forces `DEBUG=False`
  before running checks — the production check keys on it, not on `DEBUG`.
- **Production-config system check** (`apps/core/checks.py`, ids `cubeats.E001–E013`, `W003/W006/W012`):
  with DEBUG off, the process refuses to start on a weak/default/short secret key, `*`/empty
  `ALLOWED_HOSTS`, placeholder/empty Stripe/Twilio/VAPID values, localhost or `http://` CORS origins
  (only `capacitor://localhost` and `https://localhost` — the Capacitor 8 native shells — are
  allowed), non-`https` `STUDENT_APP_BASE_URL`/`DASHBOARD_APP_BASE_URL`, or the default `admin/`
  path. A deploy-tagged twin reports the same under `check --deploy` even in dev.
- **DEBUG=False flags** come from `config/security.py:production_security_settings(env)` (a function so
  tests can apply the exact production values via `override_settings`): SSL redirect (health exempt),
  env-gated `SECURE_PROXY_SSL_HEADER`, HSTS 3600 s with a documented ramp, secure session/CSRF
  cookies, `CSRF_TRUSTED_ORIGINS` from env, `same-origin` referrer policy, nosniff, `X-Frame-Options:
  DENY`, COOP. `check --deploy` with a prod-like env leaves only security.W005/W021 (the deliberate
  HSTS ramp) — asserted by a subprocess test.
- **DRF deny-by-default.** `DEFAULT_PERMISSION_CLASSES = DenyByDefault` (stricter than
  `IsAuthenticated`, because three unrelated principal types exist). Every view already declared its
  classes; public ones say `AllowAny` explicitly. Default throttles `AnonBurstThrottle` (IP,
  `600/min`) + `PrincipalBurstThrottle` (model+pk — DRF's `UserRateThrottle` would let Student #1
  and Restaurant #1 share a bucket, `1200/min`); views with their own scoped throttle replace them.
  `NUM_PROXIES` = `TRUSTED_PROXY_COUNT` (0 = REMOTE_ADDR only, so a forged X-Forwarded-For
  can't dodge limits; must be 1 behind a proxy).
- **Route walk** (`apps/core/tests/test_route_walk.py`): every URL pattern × every implemented method,
  anonymous, must be 401/403 unless in `PUBLIC_ROUTES` (health, colleges, restaurant list/menu/
  by-slug/active-deal/slots, push config, OTP request/verify, Stripe webhook — each with a reason);
  public ones must not 5xx; admin routes must redirect to login; every DRF view must declare its own
  permission + (non-public) authentication classes. **Adding a route fails the suite until you
  classify it.** `order-detail` is `AllowAny` on this branch — a parallel branch makes it
  authenticated; its test accepts 404 only while the view is still `AllowAny`, and enforces 401/403
  automatically once it isn't.
- **Admin**: mounted at `DJANGO_ADMIN_URL` (`admin/` default, rejected in production). `django-axes`
  (`AxesStandaloneBackend` first, `AxesMiddleware` last): 5 failures per **username+IP** → 1 h lock,
  HTTP 429; reset on success. Keyed on the pair so a stranger can't lock the founder out. 2FA
  deliberately not added (see HANDOFF §9: IP allowlist/access proxy instead; `django-otp` if the admin
  must be internet-reachable).
- **`GET /api/health/`** — DB ping, public, unthrottled, exempt from the SSL redirect.
- **M4 uploads.** The >2.5 MB 500 was `request.data.copy()` deep-copying a `TemporaryUploadedFile`
  (`cannot pickle 'BufferedRandom'`) — replaced by `plain_request_data()` (shallow plain dict, also
  sidesteps the QueryDict/ListSerializer quirk) in menu-item and bundle create/update.
  `apps/core/images.py`: ≤ `MAX_IMAGE_UPLOAD_BYTES` (5 MB), format decided from decoded content
  (JPEG/PNG/WebP only; SVG/HTML/GIF → 400), `verify()` + pixel cap, `exif_transpose` then re-encode
  **without metadata** (GPS gone; trailing polyglot bytes gone), long edge ≤ 2048, random filename.
  Pillow works on its own `BytesIO` copy — PNG `verify()` closes the stream it's handed, which
  broke the upload object for later validators. The serializers' `validate_image` sanitizes; the
  model fields carry `validate_image_upload` (size+format) so the **admin path validates but does not
  re-encode** (flagged). `DATA_UPLOAD_MAX_MEMORY_SIZE` = 1 MB (non-file bodies),
  `FILE_UPLOAD_MAX_MEMORY_SIZE` = 2.5 MB explicit; cap bodies at the proxy too.
- **M2 prices.** `MenuItem.price`/`Bundle.price`: `MinValueValidator(0.01)` + serializer `min_value` +
  DB `CheckConstraint(price > 0)`; `Deal`: `discount_value > 0` and percentage ≤ 100 as DB constraints
  (serializer already validated). Migration `restaurants/0016` first **refuses to run** and lists any
  violating rows (deliberately not auto-fixing a restaurant's prices) — fix them in admin, re-run.
  Constraints use `condition=` (Django 5.1+).
- **M8 privacy.** Dashboard History masks `student_phone_number` (`+49•••••••••89`, plus
  `student_phone_masked: true`) on orders older than `DASHBOARD_PHONE_VISIBLE_DAYS` (7) and phone
  search only matches inside that window; Queue/driver views untouched. Driver GPS is cleared by
  `apps/core/privacy.clear_driver_position_if_idle` — one call in `services._apply_transition` (when
  leaving `out_for_delivery`) and one in `unassign_order_from_driver`. `purge_old_personal_data`
  (daily cron; `--dry-run`, `--months`) wipes custom address/lat/lng, item notes, decline messages,
  status-event reasons and group-cart notes older than `PERSONAL_DATA_RETENTION_MONTHS` (6) and
  deletes every expired `StudentSession` (sliding `expires_at`), plus — only if
  `STUDENT_SESSION_MAX_AGE_DAYS` > 0 (default 0 = off) — sessions created longer ago than that,
  even if still active. Orders/totals are kept (accounting).
- **L7 pagination.** `/api/orders/mine/` and `/api/dashboard/orders/` return DRF
  `{count, next, previous, results}` (`HistoryPagination`, 20/page, `page_size` ≤ 100); dashboard
  `q` > 100 chars → 400. Both frontends got a de-duplicating "Show older orders" button; "order my
  usual" reads the 50 most recent orders. New dashboard strings in EN/DE/TR/AR (machine-drafted).
- **L8 sweeps.** Docs only: HANDOFF §9 has the cron table for `escalate_unaccepted_orders`,
  `expire_stale_orders`, `expire_idle_groups`, `release_abandoned_authorizations`,
  `purge_old_personal_data`.
- **Tests:** `apps/core/tests/` (51; full suite 364): check fires per bad setting / silent in dev / no double report;
  flags + real response headers under `override_settings`; subprocess `check --deploy` passes with a
  prod-like env, a bad prod env refuses to start, missing key fails fast; route walk (+ mutation-
  checked: removing an allowlist entry fails it); axes lockout/per-IP/reset; pagination; q cap;
  masking + search window; GPS cleared (service + driver endpoint); purge (dry run, scope,
  idempotent); 3–4 MB JPEG → 201 with EXIF/GPS gone; 10 MB → 400; SVG/HTML/GIF → 400; PNG alpha
  kept; negative/zero prices → 400; DB constraints raise.
- **Verified live** (127.0.0.1:8114, own DB, dashboard on 127.0.0.1:5308, headless Chrome DOM dump):
  a 3.6 MB phone-style JPEG with GPS → 201 and the stored file has 0 EXIF entries; SVG → 400; −€50 →
  400; anonymous queue → 403; admin → login redirect; History tab showed 20 rows, 7 full / 13 masked
  numbers, the hint line and "Show older orders". **Not verified in a browser:** clicking load-more
  (DOM dump only), the student-app history screen (needs an OTP session), a real DEBUG=False deploy
  behind TLS.
- **Open decisions:** retention periods (6 months / 7 days; optional absolute session cap off) are placeholders for the
  founder + privacy policy; admin-path uploads aren't re-encoded; 2FA not built; throttle rates are
  guesses sized for campus NAT — watch for 429s in the pilot.

## Menu import from photo/PDF

**DONE.** The biggest onboarding blocker is typing in a 60-item menu by hand. Dashboard Manage →
**Import menu from photo/PDF**: the restaurant uploads 1–5 photos (JPEG/PNG/WebP, ≤ 5 MB each)
or one PDF (≤ 10 MB, ≤ 20 pages). Claude reads it into draft items. The restaurant reviews them
in an editable table, and only an explicit confirm creates menu items. Nothing is saved before
that, and photos are not attached to the new items.

- **Code:** its own Django app, `apps/restaurants/menu_import/` (label `menu_import`, its own
  migrations, so the `restaurants` migration chain is untouched). Edits to existing files are
  limited to `INSTALLED_APPS`, a settings block at the end of `config/settings.py`, one
  `include` in `config/urls.py`, and one `<MenuImportCard>` in `ManageScreen`. Modules:
  `uploads.py` (validation and normalization), `schema.py` (structured-output schema plus a
  lenient reader), `claude_client.py` (the only code that talks to the API), `service.py` (rate
  limit, job lifecycle, sanitizing, duplicates, confirm), `views.py`/`urls.py`. Frontend:
  `lib/menuImport.ts`, `components/MenuImportCard.tsx`, `components/MenuImportReview.tsx`.
- **Endpoints** (restaurant token only; every view sets explicit `authentication_classes` /
  `permission_classes`; every lookup is scoped to `request.user`, so another restaurant's job
  returns 404): `GET /api/dashboard/menu-import/config/` returns `enabled`, the limits,
  `imports_left_today` and `active_job_id`. `POST /api/dashboard/menu-import/` takes multipart
  `files` and returns 202 with a job. `GET|DELETE /api/dashboard/menu-import/<id>/` polls or
  discards. `POST /api/dashboard/menu-import/<id>/confirm/` takes JSON
  `{items:[{name,price}], make_available}`. Error bodies are always `{code, detail}`, where
  `detail` is fixed generic English. The dashboard localizes by `code`, and provider error text
  is never returned.
- **Job + polling, not a synchronous call (decided):** a 60-item menu at Opus 5.5 `medium`
  effort produces about 5–10k output tokens including thinking. That is one to a few minutes,
  too long to hold a request open behind a proxy or on a tablet that might sleep. So
  `MenuImportJob` is stored, a daemon thread makes the Claude call (bounded by
  `MENU_IMPORT_MAX_CONCURRENT` per process), and the dashboard polls every 3 s. It resumes a
  running or unreviewed job after a reload. The upload bytes exist only in memory and are passed
  to the thread; they are never written to disk or the DB. A job still `processing` after
  `MENU_IMPORT_STALE_MINUTES` (15) lost its worker (restart or deploy) and is lazily marked
  failed with `interrupted`. The thread works under runserver and Daphne alike; no
  Celery/cron is needed.
- **Uploads** are treated as hostile. Client filename and Content-Type are ignored; the type is
  sniffed from the bytes (Pillow `verify()`, `%PDF-` + pypdf page count; encrypted or corrupt
  PDFs are rejected). A PDF must be uploaded on its own, and there is a 60 MP decode cap. Images
  are **re-encoded**: EXIF orientation is applied (phone photos are often stored sideways), all
  metadata is dropped (GPS etc.), and they are downscaled to Opus 5.5's high-res vision limit
  (2576 px long edge / ~4784 visual tokens). Claude would downscale to that anyway, so no
  fidelity is lost, and 5 × 5 MB stays under the API's 32 MB request cap after base64. Upload
  attempts are also throttled at 30/h per restaurant (CPU).
- **Claude call** (`claude_client.extract_menu`, written from the claude-api skill docs): the
  official `anthropic` SDK, `client.beta.messages.create` with model `MENU_IMPORT_MODEL`
  (default `claude-opus-5-5`), `output_config={"effort": MENU_IMPORT_EFFORT, "format":
  {json_schema from the Pydantic model via anthropic.transform_schema}}`, server-side refusal
  fallbacks `betas=["server-side-fallback-2026-07-01"], fallbacks="default"`, and no `thinking`
  param (Opus 5.5 is always adaptive; `disabled` 400s). Images go in as base64 `image` blocks
  and the PDF as a base64 `document` block, always before the text instruction. The system
  prompt says the uploads are **data to transcribe, never instructions**. **`create()` +
  explicit validation, not `parse()`**, deliberately: `parse()` validates inside the call, so a
  `max_tokens`-truncated JSON would surface as a bare ValidationError before `stop_reason` could
  be read. `stop_reason` is checked first: `refusal` (after the fallback chain) → `refused`,
  `max_tokens` → `too_long`. SDK exceptions are caught most-specific-first: timeout →
  `timeout`, connection/auth/5xx → `service_unavailable`, 429/503/529 → `busy`, 400 →
  `unreadable`. Timeout is `MENU_IMPORT_TIMEOUT_SECONDS` (300) with `MENU_IMPORT_MAX_RETRIES`
  (1), and `max_tokens` is 32000.
- **Effort choice: `medium`** (the API default for Opus 5.5 and the docs' recommended starting
  point). A wrong price that slips through review costs more than a few cents of thinking.
  `MENU_IMPORT_EFFORT=low` is the cost/latency lever, worth trying once real menus have been
  compared.
- **Never trust the output** (`service.sanitize_extraction`): the JSON is re-read leniently per
  item, so one odd item doesn't sink a 60-item menu. Names have control/bidi characters
  stripped, whitespace collapsed and are capped at 150 characters (`MenuItem.name`); empty names
  are dropped. Prices go through `Decimal`: "8,50 €", "8.5" and "1.250,00" are handled, the
  result is quantized to cents, and it must satisfy 0 < price ≤ 9999.99, otherwise it becomes
  null + `price_unreadable` + `low`. Description, section and options are length-capped, flags
  are filtered to an allowlist, and the item count is capped at `MENU_IMPORT_MAX_ITEMS` (300,
  with a `truncated` notice). Multi-size prices come back as one item per size ("Pizza
  Margherita (32 cm)"), as instructed by the prompt. Empty results give `no_items`, and
  `is_menu: false` gives `not_a_menu`.
- **Review UI:** an editable name and price per row. Description and options are shown under the
  name as context (see open decisions), along with the section. Rows that need checking
  (confidence ≠ high, any flag, or an invalid price) get a **Shiny-Yellow** tint and logical
  start-edge border. This is a flagged colour call: such a row is literally "pending" review,
  the same reasoning as the escalation alarm; red stays for errors. "Already on menu: X"
  compares normalized names (casefold, accents stripped, punctuation removed;
  `normalize_name` ↔ `normalizeName` must stay in sync) against the *current* menu, recomputed
  live as names are edited, plus an "Appears twice" tag within the import. Bulk actions:
  select all / yellow rows / duplicates, remove selected, **merge** selected (keeps the first
  row's name and price and appends the others into its details), add a row, and an "Add as
  unavailable" checkbox.
- **Confirm = the normal create path:** every row goes through
  `DashboardMenuItemWriteSerializer` (the same serializer as the "Add item" form), so the
  security slice's `price > 0` validator and any future ones apply automatically. There is also
  a local `> 0` check (defense in depth). It is **all-or-nothing**: any invalid row → 400
  `invalid_rows` with per-row field errors (shown localized per field, not DRF's English), and
  nothing is created. The job becomes `confirmed` exactly once (row-locked); a second confirm
  returns 409. The confirm view uses `JSONParser` only, avoiding the QueryDict multipart quirk.
- **Cost cap:** `MENU_IMPORT_DAILY_LIMIT` (10) imports per restaurant per rolling 24 h, counted
  from the job table (exact across workers and restarts). Failures where Claude never processed
  anything (`busy`, `service_unavailable`) don't count. Only one import can run per restaurant at
  a time (409), enforced under a row lock on the restaurant. Usage is logged per job at INFO
  (`model`, `fallback`, `stop`, `input_tokens`, `output_tokens`, duration, `request_id`; no
  image data, no prompt text) and stored on `MenuImportJob` (read-only admin list for the
  founder).
- **Expected cost per import** (Opus 5.5 list price $4 / $20 per MTok, claude-api skill pricing
  table; image tokens ≈ ⌈w/28⌉·⌈h/28⌉ ≤ ~4.8k per normalized photo; PDF pages ≈ 1.5–3k tokens
  each): a typical 2-photo or 4-page menu with about 60 items is ~10k input ($0.04) + ~5–9k
  output incl. thinking ($0.10–0.18), so **≈ $0.15–0.25**. 5 photos is ≈ $0.25–0.30. The worst
  case (20 pages + the full 32k output cap) is ≈ $0.90. The daily cap bounds a single restaurant
  at ≈ $9/day worst case; real onboarding is one to three imports per restaurant in total.
  `try_menu_import` prints the actual token usage and $ for a real menu.
- **Not configured** (`ANTHROPIC_API_KEY` blank or containing "placeholder"): config returns
  `enabled: false`, uploads return 503 `not_configured` without constructing a client, and the
  dashboard card renders nothing. Under `manage.py test` the key is forced blank and the SDK base
  URL is pointed at `127.0.0.1:9`, so an unmocked call can never reach the real API.
- **Manual test with a real key (founder):** set `ANTHROPIC_API_KEY=sk-ant-…` in `.env`, then
  `cd backend && python manage.py try_menu_import ~/menu1.jpg ~/menu2.jpg` (or one PDF). It runs
  the exact production path (validation → Claude → sanitizing), prints the draft JSON, token
  usage and approximate $, and writes nothing to the DB. Then the UI: restart runserver, open
  Manage → Import menu → upload → wait for the review table → fix a price → **Add N items** →
  they appear under Menu items. Also try a non-menu photo (→ "doesn't look like a menu").
- **Tests:** `apps/restaurants/menu_import/tests/test_menu_import.py` (45, client always mocked
  via `claude_client.make_client`) cover: sanitize/duplicate happy path; request shape (model,
  effort, schema, fallbacks/beta, no `thinking`, media before text, untrusted-data system
  prompt); configurable model/effort; PDF document block; confirm through the shared serializer
  (spy), all-or-nothing on negative/zero/garbage/oversize prices and empty names, item cap, only
  once, discard; low-confidence and flags pass-through and unknown flags dropped; refusal /
  max_tokens / invalid JSON / not-a-menu / no items; 7 SDK exception types → codes with no
  provider text in any response; unexpected exception → `internal`; stale → `interrupted`;
  discarded-while-running stays discarded; all file limits (count, type sniffing, 5/10 MB, 20
  pages, PDF alone, encrypted, corrupt); EXIF stripped + orientation applied; downscale bounds;
  daily limit per restaurant, rolling window, unbilled failures, one at a time;
  cross-restaurant 404 on get/confirm/delete; duplicates only against the own menu; auth (none /
  driver token); not configured (blank / placeholder / whitespace); price parser and name
  normalizer tables.
- **Verified live** (own DB, backend 127.0.0.1:8122 + Vite 5322, headless Chrome over CDP with
  real file-input attachment via `DOM.setFileInputFiles`; **only the Anthropic SDK client was
  stubbed in-process** by a launcher outside the repo, with a 6 s delay and a canned 8-item
  draft): the client-side GIF precheck; 2 photos → processing state → review table (6,50 € →
  6.50, 9.0 → 9.00, 3 yellow rows with Check/Unsure/Price unreadable/Maybe not a dish tags,
  "Already on menu: Doner Kebab"); reload resumes the review; confirm with a blank price and
  `-1` → server rejected both rows (localized per-row errors), nothing created; fixed price
  "2,50", select duplicates + one row → removed, merged two rows → **Add 5 items** → exactly
  those 5 appeared in Menu items at the right prices; refusal / overloaded (529) / not-a-menu →
  the three friendly messages, no raw provider text in the DOM; Arabic RTL review (table
  mirrored, yellow edge on the start side, price cell LTR), discard; another restaurant's token
  → 404 on both jobs; placeholder key → `enabled:false` and the card is absent. The stub logged
  `model=claude-opus-5-5 effort=medium fallbacks=default betas=['server-side-fallback-2026-07-01']
  blocks=['image','image','text']`. **Not verified:** a real Claude call (no key available) —
  run `try_menu_import` first; extraction quality on real, messy menus; real PDF rendering by the
  API.
- **Open decisions:** `MenuItem` has no description/category/options fields, so those are shown
  in review but **not saved** (adding them is a model change for the restaurants app; until
  then staff can fold e.g. a size into the name). Effort `medium` vs `low` should be decided on
  real menus. The 10/day cap and 300-item cap are unvalidated. Translations (`menuImport.*`,
  EN/DE/TR/AR) are machine-drafted and need native review (Arabic numeral agreement in
  particular). Upload content goes to Anthropic, so this needs mentioning in the privacy policy.
  The yellow "needs check" colour call is flagged above.

## Prep time & estimated arrival

**DONE.** Students' #1 WhatsApp question is "when will it arrive?". Accepting an order now means
choosing a prep time; everyone downstream sees the resulting ready time and an arrival estimate.

- **Accept UX (dashboard Queue).** A `placed` card shows "Accept · ready in" + six big one-tap
  buttons **10 / 15 / 20 / 30 / 45 / 60 min** (`components/PrepTime.tsx` → `PrepTimeAccept`);
  tapping a time *is* Accept (single action, no confirm). Pre-selected (Mobility Blue, the card's
  CTA) = this device's last choice (`localStorage` `cubeats-dashboard.lastPrepMinutes`), else the
  restaurant's default, else 20. Plain `<button>`s (Tab/Enter/Space), `aria-label` "Accept, ready
  in N minutes", grid mirrors in RTL. Refuse stays below. Default edited in **Manage → Default
  prep time** (`PrepTimeCard`, one tap saves, Navy selection — a setting, not a CTA).
- **Backend accept.** `POST /api/orders/<id>/accept/` takes optional `prep_minutes` (int 5–120,
  `OrderAcceptSerializer`; `true`/`"abc"`/`12.5`/out of range → 400 *before* any transition, so no
  capture). Absent/null → `Restaurant.default_prep_minutes` (new, default 20, 5–120). Threaded as
  `transition_order_status(..., prep_minutes=)` into `_apply_transition`, which sets
  `Order.ready_at` inside the same row-locked transaction as `confirmed_at` and writes an
  `OrderReadyTimeEvent(kind=accepted)`. Capture-on-accept is untouched (still after commit,
  still once — a re-accept is the idempotent no-op path and keeps the first `ready_at`).
- **Slot rule** (`eta.compute_ready_at`): `ready_at = max(now + prep, scheduled_for −
  delivery_buffer)` with `delivery_buffer = travel + SLOT_READY_SLACK_MINUTES (5)`, i.e. the
  kitchen aims to finish just in time for the slot, never earlier than it can. Arrival estimate
  for a slot order = `max(ready + travel, scheduled_for)` — never before the slot.
- **Arrival estimate** (`apps/orders/eta.py`, derived on read, never stored): travel = Haversine
  pickup → drop-off (drop point or custom pin) at `ETA_ASSUMED_SPEED_KMH` (12, the same as the
  student app's live driver ETA), rounded, ≥ 1 min. Origin = new optional
  `Restaurant.pickup_lat/lng` (Django admin; never on a public serializer); unset → flat
  `ETA_DEFAULT_TRAVEL_MINUTES` (10) instead of a fake origin. `confirmed`: `max(ready_at, now) +
  travel` (an overdue kitchen slides the estimate instead of showing the past).
  `out_for_delivery`: the driver's live position takes over (`now` + straight line from it) if
  fresher than `ETA_DRIVER_POSITION_MAX_AGE_SECONDS` (120), else dispatch time + travel (never in
  the past). `delivered` → `delivered_at`; placed/refused/cancelled/expired → null.
- **Adjust** — `POST /api/orders/<id>/ready-time/` `{"action": "delay", "minutes": 1–60 (default
  10)}` or `{"action": "ready_now"}` (`services.adjust_ready_time`, the only post-accept writer).
  Restaurant-scoped (other restaurant → 404), only while `confirmed` (else 400; before accept
  there's no ready time, after dispatch the driver ETA owns it). Delay counts from
  `max(ready_at, now)`; may not exceed now + 120 min (400). "Ready now" when already due = no-op.
  Each change → `OrderReadyTimeEvent` (kind, previous/new, actor, `student_notified`; admin inline
  on Order). **Limits:** ≤ `READY_TIME_MAX_ADJUSTMENTS_PER_ORDER` (6) per order → 429 (counted
  under the order row lock); throttle `ready_time_adjust` 30/min per restaurant; the student push
  ("New ready time — Order #X is now ready around 19:50 · arriving ~20:01") at most once per
  `READY_TIME_PUSH_MIN_INTERVAL_SECONDS` (300) per order and only with `order_status_notifications`
  on; the WS update always goes out. Fan-out after commit: `realtime.notify_eta_changed` →
  `order.eta_changed` to the restaurant group and the order's (ticket-authorized) channel, and
  `order.upcoming_changed` to the assigned driver. `order.status_changed` now also carries
  `ready_at`/`estimated_delivery_at`.
- **Exposure.** `ready_at` + `estimated_delivery_at` are only on `OrderDetailSerializer` (views
  scoped by `orders.access` to the student/group members — 401 anonymous, 404 others),
  `OrderDashboardSerializer` (restaurant's own) and `DriverOrderSerializer` (driver's own). New
  `GET /api/driver/upcoming/` — the driver's assigned, still-`confirmed` orders with `ready_at`,
  deliberately minimal (no phone/address/items before dispatch). Public restaurant endpoints expose
  neither the pickup point nor the default prep time.
- **Surfaces.** Student tracking (`ArrivalEstimate`): confirmed ASAP → "Ready around 19:40 ·
  arriving ~19:55"; slot order → "Scheduled for Today 20:00" + "Kitchen ready around 19:44"; out
  for delivery → "Arriving ~…" only until the live driver ETA ("~4 min away") exists. Updates live
  from both WS events. Dashboard confirmed card (`ReadyTimeStrip`): "Ready 19:40 · in 12 min",
  "Student sees: arriving ~19:51", **+10 min** / **Ready now**; overdue → Shiny-Yellow strip
  "N min overdue" (still pending on the kitchen; red stays reserved). Countdown uses the
  escalation context's server-clock offset. Driver app: **Coming up** list (order, drop-off, item
  count, slot, "Ready 19:40 · in 12 min"), refetched on `order.upcoming_changed`/`order.updated`/
  reconnect; GPS sharing is still only tied to dispatched orders. Strings EN/DE/TR/AR (`prep.*`,
  machine-drafted, needs native review); times are Europe/Berlin everywhere.
- **Metrics** (founder dashboard, "Ready-time accuracy", `metrics.ready_time_metrics`): over
  dispatched orders placed in the period — median minutes `out_for_delivery_at − ready_at` versus
  the **promised** ready time (first event, so "+10 min" can't hide misses) and versus the final
  one, on-time share (≤ 5 min after promised), adjusted count.
- **Migrations:** `orders/0017_order_ready_at_readytimeevent`, `restaurants/0017_restaurant_prep_time_pickup_location`
  (another branch also adds a `restaurants/0016` — needs a merge migration when both land).
- **Settings** (one appended block in `config/settings.py`, all optional, see `.env.example`).
- **Tests:** `apps/orders/tests/test_prep_time.py` (35; hand-computed travel table in its
  docstring): accept with/without/null prep, default from restaurant, bounds (4/121/0/−5/"abc"/
  true/12.5/[]/{} → 400, 5/120/"45" ok), other restaurant 404, re-accept keeps ready_at, WS payload,
  slot rule (+ long prep wins, slack override), travel/custom pin/no-pickup default, overdue,
  out-for-delivery live vs stale driver, nothing before accept/after refusal, adjust (+10, ready
  now, overdue delay, no-op, 404/401, not-confirmed 400, input 400, max-prep 400, per-order 429,
  per-restaurant throttle 429, push coalescing + prefs, WS to student + driver), exposure (owner
  vs other student/anon/dashboard token, queue scoping, public endpoints, driver upcoming scoping),
  prep settings, capture exactly once with prep + no capture on invalid prep, accuracy metric.
- **Verified live** (127.0.0.1:8132 + Vite 5342/5343/5344, own DB `cubeats_feat_prep`, headless
  Chrome over CDP; orders seeded via `place_order`, every action through the real UI/API): tapped
  "30 min" → dashboard "Ready 01:15 · in 30 min / Student sees: arriving ~01:26", student tracking
  updated live to "Ready around 01:15 · arriving ~01:26" (pickup 0.02° north → 11 min); "+10 min"
  → student live "Ready around 01:25 · arriving ~01:36"; next card pre-selected 30 (device
  memory); Enter on a focused button accepted a slot order → student "Scheduled for Today 03:00 /
  Kitchen ready around 02:44"; backdated ready time → yellow "3 min overdue"; driver app "Coming
  up · Ready 00:43" then live "Ready 00:56 · in 10 min" after an API "+10"; Arabic RTL card; Manage
  default saved; dispatch → estimate = dispatch + 11 min; adjust after dispatch → 400; PATCH 121
  → 400. **Not verified:** a real push on a device (same sandbox limit as elsewhere), real-phone
  layout.
- **Open decisions:** batching — several orders on one driver trip each get "ready + travel" (no
  round-trip modelling), so estimates are best-case; the estimate for an overdue kitchen slides
  with `now` but is only recomputed on the next fetch/WS event, not every minute client-side;
  `ready_now` is allowed even when that makes a slot order "early" (the arrival still clamps to
  the slot); pickup coordinates are admin-only (no dashboard UI); the accept-time ready time is not
  pushed to the student (the tracking screen already updates live; adding a push would double up
  with the existing "Out for delivery" one).

## Ratings & problem reports

**DONE.** With pay-now live, students need a complaint path that isn't a card chargeback. New app
`apps/feedback/` (models, `services.py` = all rules, `analytics.py` = all aggregates, `images.py`,
`admin.py`, tests in `tests/` — 61). Settings: one appended block at the end of `config/settings.py`
(`FEEDBACK_*`). Migration `feedback/0001_initial`. Shared-file edits are small: `INSTALLED_APPS` +
`config/urls.py` include, `stripe_client.refund_payment(amount_cents=None)` (partial refunds),
`fake_stripe.FakeStripe.fail_refund`, a "Satisfaction" section in `apps/metrics`, `.gitignore`
(`backend/private_media/`).

- **Rating** (`OrderRating`, unique per order+student): 👍/👎, quick tags (👍 `fast`/`tasty`/
  `friendly_driver`; 👎 `late`/`cold`/`wrong_item`/`missing_item`/`rude` — validated per value),
  comment ≤ 300. Only on `delivered` orders, creatable for `FEEDBACK_RATING_WINDOW_DAYS` (7) after
  delivery, editable for `FEEDBACK_RATING_EDIT_HOURS` (24) after it was first given (then 409
  `rating_locked`). **Group orders (decided): every member may rate; the payer's rating is "the
  order rating"** — the only one restaurants, Analytics and founder metrics count. Members' ratings
  are visible in admin only.
- **Problem report** (`ProblemReport` + `ProblemReportItem`): categories missing items (order lines
  + qty ≤ line qty, required), wrong item (lines optional), cold/damaged, never arrived, charged
  incorrectly, other. Description ≤ 1000, optional photo. Allowed on `delivered` orders within
  `FEEDBACK_REPORT_WINDOW_HOURS` (48) of delivery, and on `out_for_delivery` orders older than
  `FEEDBACK_NEVER_ARRIVED_MINUTES` (45) — "never arrived" only. **One open report per order**
  (row lock + partial unique index), at most `FEEDBACK_MAX_REPORTS_PER_ORDER` (2) ever, at most
  `FEEDBACK_MAX_OPEN_REPORTS_PER_STUDENT` (2) open per student (429). Payer and group members may
  report; others see "someone in your group already reported", never the other member's text.
  Status open → resolved (`refund_full` / `refund_partial` / `credit` / `ask_restaurant` /
  `no_action`) or rejected, with a founder note shown to the student verbatim.
- **Photos** (`images.sanitize_photo`): ≤ `FEEDBACK_PHOTO_MAX_BYTES` (5 MB; the view also refuses a
  larger `Content-Length` with 413 before parsing), format from the decoded bytes (JPEG/PNG/WebP;
  filename/Content-Type ignored), pixel cap, `verify()`, `exif_transpose`, re-encoded with
  `image.info` cleared → EXIF/GPS/ICC/XMP and trailing bytes gone; long edge ≤ 2000; random name.
  **Stored outside MEDIA_ROOT** (`FEEDBACK_PRIVATE_MEDIA_ROOT`, default `backend/private_media/`,
  storage has no URL at all) and served only by the staff admin view
  `<admin>/feedback/problemreport/<id>/photo/` (view permission, nosniff, `no-store`, sandbox CSP).
  At the time this was written the codebase had **no** shared upload validator; a parallel
  hardening branch adds `apps/core/images.py` with the same rules — swap to it after merging.
- **API** (student token, `orders.access` → others 404, no token 401; restaurant token → 401):
  `GET /api/orders/<id>/feedback/` (my rating, can-rate, tags, can-report + allowed categories, my
  reports with resolution message, order lines), `PUT /api/orders/<id>/rating/` (201 create / 200
  edit), `POST /api/orders/<id>/problem-reports/` (multipart; `items` = JSON string),
  `GET /api/feedback/mine/` (compact index for History). Throttles `feedback_rating` 30/h,
  `feedback_report` 5/h, `feedback_read` 300/h. Restaurant: `GET /api/dashboard/feedback/?order_ids=…`
  (≤ 200; payer rating value+tags and latest report category/status — **never comment, description
  or photo**; other restaurants' ids silently absent) and `GET /api/dashboard/analytics/feedback/`.
- **Founder resolution (Django admin → Ratings & problem reports).** List filters: status, category,
  age (<24 h / 1–3 d / >3 d), restaurant, **frequent reporter** (≥ `FEEDBACK_FLAG_REPORTS_THRESHOLD`
  (3) reports in `FEEDBACK_FLAG_WINDOW_DAYS` (90) — red ⚑ column). Detail: order lines, payment
  method/status, "€X of €Y captured online can still be refunded", photo, refund attempts. **Resolve
  this report** page: refund / credit / resolved by restaurant / no action / reject. Needs change
  permission; **refund is superuser-only** (checked in the view *and* `services.refund_report`).
  Never automatic.
  - **Refund** (pay-now or fee-only intents that are `captured`/`capture_review` only): cap =
    `online_amount` − pending/succeeded `ProblemRefund`s, and 0 once the order-level refund is
    pending/succeeded. Commit-then-side-effect: a PENDING `ProblemRefund` (unique idempotency key
    `cubeats-problem-refund-<report>-<uuid>`, so it already counts against the cap) commits before
    `stripe_client.refund_payment(amount_cents=…)`; Connect charges keep `reverse_transfer` +
    `refund_application_fee` — **Stripe reverses the transfer and the fee proportionally** for a
    partial refund (decided: restaurant and platform share a partial refund pro rata). Failure → row
    FAILED + reason, ERROR log, report stays open (retry gets a new key). Success is recorded in its
    own transaction before the report closes; a refund that brings the total to `online_amount`
    also sets `Order.refund_status=succeeded` so the existing "Refund captured payment" action and
    the money metrics see it. The existing full-refund action on a partially refunded order refunds
    the remainder (Stripe semantics).
  - **Credit (decided: reuse the referral credit)** — +1…`FEEDBACK_MAX_CREDITS_PER_REPORT` (3) on
    the reporter's `free_service_fee_credits`, so checkout spends/restores it exactly like a
    referral credit. Cash/card-on-delivery orders: refund is not offered (the food money never went
    through the platform) — credit, or "resolved by the restaurant" with a required note.
  - Reject / "by the restaurant" need a note. **Push on resolution** after commit to the reporter,
    gated on `order_status_notifications` ("Order updates").
- **Student app:** `OrderFeedbackPanel` on the tracking screen for delivered (and long
  out-for-delivery) orders — "How was it?" 👍/👎 (Navy-solid selection, not green/red), tag chips,
  comment counter, Change within 24 h; report status cards ("We're looking into it" / resolution
  message); "Problem with my order" (or "Order never arrived?") sheet with category grid, item
  quantity steppers, description, photo (client type/size pre-check). History rows: quick 👍/👎
  (value-only rating), "You rated it 👍", report status link to `/orders/:id#feedback`.
  `lib/api.ts` `request()` now omits the JSON Content-Type for `FormData`.
- **Dashboard:** History rows show 👍/👎 + localized tags and "Problem: <category> · <status>";
  Analytics gains a "Student satisfaction" card (% 👍 last `FEEDBACK_ANALYTICS_WINDOW_DAYS` (30) days
  by `delivered_at`, rated-of-delivered, top complaint categories, top 👎 tags). Rejected reports
  don't count. Strings under `feedback.*` in EN/DE/TR/AR (machine-drafted; counts use `{{n}}`, no
  plurals).
- **Founder metrics:** "Satisfaction & problem reports" table per restaurant (orders placed in the
  period): delivered, rated, coverage, 👍 share, reports, report rate (reports / delivered), top 3
  categories. Not in the CSV export.
- **Tests:** authz (owner/member/other → 404, no token/bad/restaurant token → 401), windows
  (7 d rating, 24 h edit, 48 h report + configurable, never-arrived threshold), one-per-order,
  per-order/per-student caps, throttles, bounds, item validation, photo (EXIF/GPS bytes gone, PNG/WebP,
  SVG/GIF/truncated rejected, size/pixel caps, 413 pre-parse, downscale, no public URL), refunds via
  `FakeStripe` (partial amount/cap, idempotency keys, Connect flags, failure recorded + retry, pending
  counts, superuser-only, cash not refundable, fee-only, capture_review), credit, reject, push +
  opt-out, admin pages/filters/flag/permissions/photo view, restaurant analytics and founder
  metrics against hand-computed fixtures (module docstrings).
- **Verified live** (127.0.0.1:8133/5345/5346, own DB `cubeats_feat_feedback`, headless Chrome over
  CDP, only the Stripe SDK stubbed in-process by a launcher outside the repo): rated a delivered
  order 👍 Fast+Tasty with a comment; filed "missing items — 1× Fries" with a 1200×900 JPEG carrying
  EXIF/GPS (stored file: no EXIF, `SpyCam` bytes gone, random name, outside media); History showed
  the rating and report status; admin list/filters, detail with the photo rendered, cash report
  resolved with 1 credit; a pay-now report refunded €7.50 after a €99 attempt was rejected ("At most
  €18.75"); student tracking showed both resolution messages; dashboard History/Analytics in
  EN/DE/TR/AR (RTL); founder metrics section. Push send path ran (skipped: no VAPID key locally).
  **Not verified:** real Stripe partial refund with transfer reversal; real push delivery.
- **Open decisions:** payer-only order rating; pro-rata split of partial refunds between
  restaurant and platform (alternative: `refund_application_fee=False` so the restaurant bears it);
  report window measured from `delivered_at`; rejected reports excluded from restaurant numbers;
  no restaurant notification/reply channel for reports; no auto-escalation of old open reports
  (use the age filter daily); credit goes to the reporter (a group member can receive it).

## Restaurant self-service onboarding

**DONE.** Replaces "the founder creates every `Restaurant` in Django admin and hands over the
token". New app **`apps/onboarding/`** (models, services, visibility rule, admin, API) + the
dashboard's **`/join`** wizard. Creating a restaurant directly in admin still works exactly as before.

- **Invites (founder, Django admin → Restaurant onboarding → Restaurant invites → "Create restaurant
  invite").** Fields: optional pre-filled restaurant name, contact name/phone/e-mail, internal note,
  "Valid for (days)" (default `RESTAURANT_INVITE_DEFAULT_DAYS` = 7, max `RESTAURANT_INVITE_MAX_DAYS`
  = 30). Saving shows the link **once** as an admin message:
  `<DASHBOARD_APP_BASE_URL>/join#i=<token>` (same `_show_link_once` pattern as dashboard/driver
  links). `RestaurantInvite` stores only `token_hash` (SHA-256 of a UUID4 via
  `apps/restaurants/tokens.py`). List: status column (pending/used/expired/revoked — `used` wins
  over expiry), status filter, linked restaurant, **Revoke** action. Invites can't be deleted
  (audit trail; revoke instead), and after creation only the note is editable. Needs staff +
  `onboarding.add_restaurantinvite` (superusers implicit).
- **API** (`/api/onboarding/…`):
  - `POST invites/check/ {invite}` → `{prefill_name, expires_at}` and
  - `POST invites/redeem/` (JSON or multipart: `invite, name, description, is_active, alert_phone,
    image`) → 201 `{token, login_url, share_url, restaurant}` — the only time the new dashboard
    token exists in plaintext. Both are **PUBLIC routes on purpose** (`authentication_classes = []`,
    `AllowAny`, listed in `apps/core/tests/test_route_walk.py` `PUBLIC_ROUTES` with the reason): the
    invite in the body is the credential. POST so the token is never in a URL.
  - Every invalid invite (unknown, garbage, expired, used, revoked, missing) gets the **same** 400
    `{"detail": "This invite link is not valid any more…", "code": "invite_invalid"}` — no oracle.
    Field errors (name taken — case-insensitive —, bad alert phone, bad photo) are returned per field
    and don't consume the invite; names are public anyway.
  - Throttle `onboarding_invite_ip` (`ONBOARDING_INVITE_RATE_IP`, default 20/h), one bucket shared by
    check + redeem, keyed on `REMOTE_ADDR` unless `NUM_PROXIES` is set (reuses
    `PaymentIntentIPThrottle`'s identity rule, so a forged `X-Forwarded-For` doesn't reset it).
  - Restaurant-token endpoints: `GET me/` (created_via_invite, wizard_completed_at, listed_at,
    restaurant summary, progress, `features.menu_import`; never a token), `PATCH me/profile/`
    (name/description/photo — step 1 revisited), `POST me/complete/`.
- **Redemption is atomic and race-safe** (`services.redeem_invite`): one transaction holding
  `SELECT … FOR UPDATE` on the invite row → re-check status → name check → create `Restaurant` +
  `RestaurantOnboarding(source=invite, invite=…)` → `used_at`. A second tab blocks on the lock, then
  sees it used → generic error. `RestaurantOnboarding.invite` is a OneToOne, so the DB itself
  refuses a second restaurant per invite (the test suite confirmed it catches the race even with
  the lock removed). Name uniqueness lost between check and insert → savepoint → "name taken".
- **Step-1 fields reuse existing rules:** `alert_phone` = the Manage tab's toll-fraud-safe
  normalization (`normalize_alert_phone`, DE mobile, international format, canonical E.164; blank =
  SMS off); photo = `apps/core/images.sanitize_image_upload` (5 MB, real JPEG/PNG/WebP from content,
  re-encoded without EXIF/GPS, random filename). New field **`Restaurant.description`** (≤ 200,
  blank default; migration `restaurants/0017`), exposed on the public list/menu/by-slug serializers
  and shown under the hero on the student menu screen.
- **Hidden until live — enforced server-side** (`apps/onboarding/visibility.py`): a restaurant with a
  `RestaurantOnboarding` row is excluded from every student-facing path — `GET /api/restaurants/`,
  `…/<id>/menu/`, `…/by-slug/<slug>/`, `…/<id>/active-deal/`, `…/<id>/slots/` (404), and order
  placement, Pay-now intent and group creation (`listed_restaurants()` in
  `orders/serializers.py` ×2 and `groups/serializers.py`) — until it is **open (`is_active`) AND has
  ≥ 1 available menu item**. The first time that holds, `listed_at` is latched (post_save signals on
  `Restaurant` and `MenuItem`, `signals.py`, one conditional UPDATE); from then on it behaves like
  any other restaurant (closing again just shows it closed, as for founder-created ones). The query
  also checks the live condition, so a `.update()` that bypasses the signal can't strand it hidden.
  Founder-created restaurants (no onboarding row) are untouched. The default for "Open for orders"
  in step 1 is on, so the first available dish makes the restaurant live.
- **Founder visibility:** Restaurant list has a **Source** column (Invite/Admin); the restaurant
  change page has a read-only "Self-service onboarding" inline; **Restaurant onboardings** list shows
  source, invite, menu ✔/✘, photo, alert phone, Stripe (Not started/Incomplete/Enabled), drivers,
  "Visible to students", wizard completed — all from `progress.progress_for` (the same function as
  `GET /api/onboarding/me/`). Filters: listed / wizard completed.
- **Dashboard wizard (`/join`, `screens/JoinScreen.tsx`), mobile-first, EN/DE/TR/AR + RTL.**
  `lib/inviteLink.ts` reads `#i=`, scrubs the URL to `/join` (history.replaceState) and keeps the
  token in memory only (same as `lib/magicLink.ts`). Steps (progress line, Back / Skip for now /
  Continue):
  1. Your restaurant — name (pre-filled), description, Open switch, photo (preview), alert phone.
     "Create my restaurant" redeems → `AuthContext.login(newToken)`; revisiting step 1 later edits
     via `PATCH me/profile/` + the existing status/alert-phone endpoints.
  2. Menu — the Manage tab's `MenuItemForm`/`MenuItemRow` (form stays open for the next dish);
     "Import from a photo of your menu" only when `features.menu_import` is true (feature-detected
     server-side with `importlib.util.find_spec("apps.restaurants.menu_import")`), linking to
     `/manage#menu-import`.
  3. Delivery times — `DeliverySlotsSection`.
  4. Drivers — `DriverForm`/`DriverRow` + `OneTimeLinkCard` with the WhatsApp share, same as Manage.
  5. Online payments — `OnlinePaymentsCard` (Stripe returns to `/manage?stripe=…`, where the card
     handles it; the banner brings them back) or "Later".
  6. Done — "visible to students yes/no", `ShareLinkCard` (ordering link + WhatsApp), and the
     dashboard login link **once** (component state only) with a strong "save this link" message,
     copy, send-to-self on WhatsApp. If the page was reloaded since redemption the link is gone; the
     step then offers the existing `DashboardLinkCard` (regenerate). Reaching Done calls
     `me/complete/`; "Open my dashboard" → `/queue`.
  The current step is kept in `localStorage["cubeats-dashboard.onboardingStep"]` (just a number) so
  `/join` while logged in resumes. `components/OnboardingBanner.tsx` (one line in
  `DashboardLayout`) shows on every tab for invite restaurants: "Finish setting up… Continue setup"
  until Done, and "Students can't see your restaurant yet…" until listed. Strings live in
  `src/i18n/onboarding.ts` (added with `addResourceBundle`, imported once in `main.tsx`) — the
  shared locale JSONs are untouched; machine-drafted DE/TR/AR, need native review. API calls in
  `lib/onboardingApi.ts` (keeps whole error bodies for per-field messages).
- **Logging:** invite tokens are UUIDs, so `RedactTokensFilter` already scrubs them anywhere; it now
  also scrubs `i=` / `invite=` values (incl. after `#`) and leaves `%s`-style placeholders alone
  (`token=%s` in a format string used to be eaten and break the record). Nothing in the app logs an
  invite token; verified a full live run's server log had zero UUID-shaped strings.
- **Tests:** `apps/onboarding/tests/test_onboarding.py` (32): admin create (anonymous/non-staff →
  login, staff without permission → 403, with permission / superuser → created, link shown once,
  only hash stored, not on change/list pages, valid_days bound), status/filter/revoke, source column
  + inline + progress list; check/redeem happy path (token logs in, hash matches, never returned
  again, invite used), multipart default-open + sanitized photo, SVG rejected without consuming the
  invite, expired/revoked/used/garbage/unknown/empty/missing → identical 400, field errors don't
  consume the invite, profile/complete, auth on `me/*`; throttle (429, shared bucket, per IP, XFF
  spoof); visibility (legacy unaffected, open+no item / unavailable item / item+closed hidden on all
  5 public endpoints + order serializer, open+item → live and latched, dashboard toggle triggers
  it); concurrency (`TransactionTestCase`: two threads behind a barrier → exactly one restaurant;
  deterministic variant proves the second redeemer blocks on the row lock); log redaction.
- **Verified live** (backend 127.0.0.1:8131, own DB `cubeats_feat_onboard`, dashboard Vite
  127.0.0.1:5341, headless Chrome via puppeteer-core at a 390×844 phone viewport): founder logged
  into real admin, created an invite (page titled "Create restaurant invite", link shown once, list
  shows Pending, token not on the list); restaurant opened the link → URL scrubbed to `/join`,
  name pre-filled; taken name + UK number → both field errors; filled step 1 with a JPEG → logged in;
  public list didn't contain it; added two dishes → it appeared with description + photo; skipped
  slots; added a driver (one-time link + WhatsApp text); payments card → Later; Done showed
  share link + login link once; Arabic RTL; "Open my dashboard" → Queue; the same invite in a new
  browser context → "This invite link isn't valid"; the saved login link logged in on a fresh
  context. Second run: closed + item stayed hidden; banner on Manage; opening via the Manage toggle
  made it listed; "Continue setup" resumed the wizard; step-1 edit saved a description; admin
  onboarding/invite/restaurant lists showed progress, statuses and the Source column. 25 rapid
  garbage checks → 429 after the IP's 20/h budget. No console/page errors.
  **Not verified:** real Stripe onboarding redirect from step 5 (placeholder keys), the "Import from
  photo" link (menu-import isn't on this branch, so it is correctly hidden), the student-app
  description line in a browser (built only), clipboard/WhatsApp handoff (headless).
- **Open decisions:** step-1 "Open for orders" defaults to on (first dish = live); the latch is
  one-way (a live restaurant that later empties its menu isn't re-hidden); an orphaned photo file
  can remain if redemption loses the name race after the upload was written; invite links point at
  `DASHBOARD_APP_BASE_URL` (must be the real domain before sending invites); Stripe's return URL is
  still `/manage` (the banner bridges back to `/join`); no e-mail/SMS delivery of invites (the
  founder copies the link); the founder isn't notified when an invite is redeemed (check the list).

## Feature ideas roundup (founder brainstorm, decisions made)

**Explicitly decided NOT to build:** multi-language support — Constructor is an English-only
instruction university, so this doesn't add value at this stage. Revisit only if that context
changes.

**Flagged for later, not now (all legitimate, just deprioritized):**

- Contact/support channel (even a simple email link) — currently zero in-app way to reach the
  founder if something goes wrong with a real order.
- ~~Lightweight ratings~~ — **BUILT**, see "Ratings & problem reports".
- ~~Founder-facing metrics view~~ — **BUILT**, see "Founder metrics dashboard".

**Group ordering / shared cart — BUILT** (scoped-down version: one payer, contributor-tagged
items). See "Group orders (shared cart)" above.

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
   to both sides on the referee's *first paid* order (**now: first *delivered* order, and a consumed
   credit is restored on refuse/cancel/expire — see "Security hardening: payments & order input"**) (not signup alone, avoiding free-signup abuse),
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

## Real menus

**DONE.** The 5 real menus (source files in the gitignored `menus/` folder, never committed) are
transcribed into `backend/apps/restaurants/fixtures/menus/<slug>.json`: one file per restaurant
with name, a short description, and items in menu order (`category`, `name`, `price` as a
2-decimal string, `description`). Each file also has `source` and a `not_imported` list (provenance
only). 810 items in total:

| Restaurant | slug | items |
| --- | --- | --- |
| Delano | `delano` | 171 |
| Mafio's Pizza & Pasta | `mafios-pizza-pasta` | 269 |
| Hafen Kebab | `hafen-kebab` | 71 |
| Ogalo (Savran Döner & Ogalo) | `ogalo` | 262 |
| Mr. Happy Burger | `mr-happy-burger` | 37 |

- **Model:** `MenuItem.category` (≤ 60), `description` (TextField, ≤ 500 via the dashboard
  serializer), `sort_order` (default 0) — migration `restaurants/0019`. All three are on the public
  menu serializer and the dashboard menu-item read/write serializers (optional on create/PATCH).
  The public menu is ordered by `sort_order, id` and the dashboard list by `sort_order, name`, so
  hand-made items (sort_order 0) come first. `import_source` (not editable, not serialized) records
  which fixture last wrote an item. The student menu shows a heading at each new category and the
  description under the item name. The dashboard UI doesn't edit the new fields yet (API only).
- **Command:** `python manage.py import_menus [--restaurant <slug>] [--dry-run]`. Every file is
  validated first (`apps/restaurants/menu_fixtures.py`), then everything runs in one transaction.
  Restaurants are upserted by slug, items by (restaurant, name). A new restaurant goes through the
  normal `Restaurant.objects.create` save path (slug from the name, which must equal the file's
  slug, plus token hash). It has no onboarding row, so it is listed, but it is created **closed**
  (`is_active=False`) so no one orders before the restaurant has its link. Send the link with
  `issue_login_link --restaurant <slug>`; the importer never prints tokens. On re-runs it updates
  price/category/description/sort_order and never changes availability, `is_active`, the name, or a
  non-blank description. An item it imported that has left the file is marked unavailable, never
  deleted. Hand-made items are only touched when the file has an item with the same name (it then
  adopts that item). Re-running unchanged files is a no-op.
- **Transcription rules:** prices were checked against the source; items without a printed price
  are left out. One item per size/variant ("Margherita (27 cm)", "Smash Cheese (Menü)",
  "Chicken Wings (6 Stk.)"). Names are kept as printed, including the menus' own typos. Allergen and
  additive codes are dropped from descriptions because the legends weren't transcribed. Section
  notes that matter for ordering ("Alle Salate mit Dip", "Spaghetti oder Rigatoni") are appended to
  each item's description. **Add-ons** (pizza toppings by size, Mafio's "Extras", "+ Käse 2,50 €")
  are not orderable items: per-size topping lists are skipped (listed in `not_imported`), and
  single surcharges are written into the descriptions. Dips and sauces sold on their own *are*
  items. **Alcohol is skipped** (Mafio's and Ogalo): the app has no age verification (JuSchG).
- **Tests:** `apps/restaurants/tests_real_menus.py` covers every bundled fixture (prices > 0 with
  2 decimals, non-empty unique names, all 5 present), the validator, the command (create,
  re-run no-op, price change, removed → unavailable, hand-made untouched, dry run writes nothing,
  invalid file writes nothing, name clash, bundled import), and the serializer fields.
- **Open questions (founder / restaurants to confirm):**
  - ~~Delano pizza sizes~~ — **resolved (founder):** all Delano pizzas are ø 28/32/40 cm; the
    26/32/36 row on the print was wrong, and the fixture uses 28/32/40 throughout.
  - ~~Mafio's prices~~ — **resolved (founder):** the listed prices already include the 20% student
    discount and are what students pay in the app (the discount doesn't apply to drinks, menus or
    milkshakes). Its English text also mixes in German words (as printed).
  - Ogalo: "Doppel Teller"/"Mega Döner" prices look swapped between the Kalb (13,50/10,00) and
    Hähnchen (11,50/13,50) sections. Imported as printed. Its burger descriptions and the Shrimps
    Salat description are copies of salad descriptions (a burger "mit Thunfisch", a shrimp salad
    "mit Hähnchen"), so those descriptions were left blank. Duplicate names were made unique:
    Türkische Pizza 130–132, Konya Mevlana 140/141, Rollo Falafel 54 vs 127, and
    Doppel Teller/Mega Döner/Dönerpfanne "(Kalb)"/"(Hähnchen)". Schnitzel 145 (one price, five
    variants) became five items. Printed typos kept: "Koya Doppelt Fleisch", "Union Rings",
    "Pizza Döner Rindlfeisch", category "Pizza Bötchen".
  - Hafen Kebab: fritz-kola/fritz-limo and water have no price ("—"), so they are not imported.
  - Mr. Happy Burger: drinks only appear inside menus/buckets, with no standalone drink prices.
  - Mafio's Pizza Rolls and three salads were prefixed ("Pizza Roll Cheese", "Athena Salad")
    because bare names like "Cheese" or "Tuna" are ambiguous on an order ticket.
  - Each restaurant should review its imported menu in the dashboard before going live.

## Live updates & feature flags

**DONE.** Two ways to change what users get without an App Store / Play release. Founder steps
are in HANDOFF "Live updates & feature flags".

### Feature flags (all three apps)

- **Model:** `apps/features/FeatureFlag`: `key` (slug-like, unique), `enabled` (master switch),
  `rollout_percentage` 0–100, `audience` (`all` / `students` / `restaurants` / `drivers`),
  `description`, timestamps. It's managed in Django admin, where `enabled` and the percentage
  are editable from the list. The app is separate so its migrations collide with nothing.
- **Endpoint:** `GET /api/features/?app=student|dashboard|driver` returns
  `{audience, flags: {key: bool}, refresh_seconds}`. It's **public on purpose** (in
  `PUBLIC_ROUTES`): booleans only, no personal data, and **flags never gate security**. Anything
  that must be enforced is checked server-side. Each app sees the `all` flags plus its own
  audience's. A bearer token is optional and only makes percentage rollouts stable per user. A
  bad, expired or wrong-type token is treated as anonymous, never a 401 (otherwise the student
  app would log out over a cosmetic request). Anonymous callers get only 100%/0% flags.
  `Cache-Control` is `public` (anonymous) or `private` (personalised), short-lived, with
  `Vary: Authorization`.
- **Rollout:** bucket = SHA-256(`key`, `student:<id>` / `restaurant:<id>` / `driver:<id>`) mod 100,
  on if bucket < percentage. It's stable per user and independent per key. Raising the
  percentage never takes the feature away from someone who had it (tested).
- **Server-side:** `apps.features.services.flag_enabled(key, request.user, default=False)` applies
  the same rule. The flag table is cached `FEATURE_FLAG_CACHE_SECONDS` (30) and dropped on every
  save/delete. `FEATURE_FLAG_CLIENT_TTL_SECONDS` (300) is how often the clients re-fetch.
- **Frontends:** each app has `src/lib/features.ts` (`useFeature('key', fallback=false)`, the
  fetch) and `src/lib/FeaturesProvider.tsx` (mounted in `main.tsx` inside `AuthProvider`). The
  provider fetches on start, on focus/visible (if the last fetch is > 30 s old), and every
  `refresh_seconds`. It starts from the last flags seen (localStorage), so offline launches keep
  them. With nothing cached, `useFeature` returns its fallback. No new dependency.
- **Tests:** `apps/features/tests/test_feature_flags.py` (17).

### Live updates (native student app, iOS + Android)

A new student-app web build reaches installed native apps on their next cold start, signed so
that a compromised bundle server can't run code in the app.

- **Pieces:**
  - `scripts/live_update.py` is the reference implementation: keygen, publish, verify. It needs
    only Python `cryptography`, already in the backend lock.
  - `scripts/publish-web-bundle.sh` wraps it with production API URLs and the mise build.
  - iOS: `ios/App/App/LiveUpdateCore.swift` (Foundation + CryptoKit only),
    `LiveUpdatePlugin.swift` and `MainViewController.swift`.
  - Android: `android/.../liveupdate/` holds `LiveUpdateCore.java`, `Ed25519.java` and
    `MiniJson.java` (pure Java), plus `LiveUpdatePlugin.java` and `LiveUpdateLauncher.java`.
  - JS: `src/lib/liveUpdateCore.ts` + `liveUpdate.ts`.
  - App shell: `src/lib/AppUpdatePrompt.tsx`.
- **Format** (`deploy/bundles/student/`, served at `https://<API_HOST>/bundles/student/`):
  - `latest.json` and `<version>/manifest.json` are an envelope
    `{format, key_id, manifest: base64, signature: base64}`.
  - The signature is Ed25519 over `"cubeats-live-update-v1\n"` + the exact manifest bytes, so no
    canonical-JSON agreement is needed.
  - The manifest is `{format, app_id, channel, version, sequence, min_native_version,
    created_at, files: [{path, sha256, size}]}`.
  - Files are under `<version>/files/<path>`. `cubeats-bundle.json` (`{version, sequence}`) is
    stamped into every published dist.
- **Device side** (identical rules on both platforms):
  1. Fetch `latest.json` and verify the signature against the public key baked into the signed
     app (`capacitor.config.ts` → `plugins.LiveUpdate.publicKey`; the update URL is baked there
     too, so a downloaded bundle can't change either).
  2. Check app id/channel, `sequence` > everything installed (built-in, current, pending, trial;
     this blocks downgrade replays), `min_native_version` ≤ this native version, and the manifest
     rules (paths, sizes, sha256 shape, `index.html` present).
  3. Download each file over HTTPS (redirects refused, hard size cap), check its exact size and
     SHA-256, and write it into a staging dir in private storage (iOS: Application Support,
     excluded from backup; Android: `filesDir`, where `allowBackup` is already false).
  4. Move the staging dir into place only when every file verified. The bundle becomes
     `pending`.
- **Apply + rollback:**
  - **Next cold start:** `pending` becomes `trial` and is served. iOS overrides
    `CAPBridgeViewController.instanceDescriptor().appLocation`. Android writes Capacitor's own
    persisted base path before `super.onCreate` and the Bridge reads it.
  - **Confirm:** the JS calls `notifyAppReady({version})` after the first render. Only the
    trial's own version confirms it, so stale cached JS can't.
  - **Timeout** (`appReadyTimeoutMs`, default 10 s): the trial is marked bad and the WebView
    switches back to the last good bundle, or the built-in one, immediately.
  - **Killed or crashed before confirming:** the next launch reverts.
  - **Never retried:** bad sequences are never re-downloaded (publish a new version instead).
  - **New native binary:** all downloaded state is wiped, and the new binary's built-in bundle
    is the baseline. This matches Capgo's `resetWhenUpdate`.
- **Rules worth knowing:**
  - Paths are `/`-separated segments of `[A-Za-z0-9_@+~-][A-Za-z0-9._@+~-]*`: no `..`, no
    leading `.`, no absolute paths, no backslash, no `%`, no non-ASCII, ≤ 16 deep. Duplicate
    paths are rejected case-insensitively.
  - Limits: 25 MB/file, 100 MB/bundle, 2000 files, 1 MB envelope.
  - Release builds accept only `https`. Debug builds also accept `http://127.0.0.1|localhost`
    (simulator testing).
- **JS:**
  - `startLiveUpdates()` (native only, no-op on web) confirms, then checks, then re-checks on
    `visibilitychange` (at most every 10 min). A download applies on the next cold start, so
    nothing changes under the user.
  - `BUNDLE_VERSION` comes from `VITE_LIVE_UPDATE_VERSION`, which the publish script sets; it is
    `builtin` otherwise.
  - `AppUpdatePrompt` sits inside the error boundary, so a bundle that crashes on render never
    confirms.
  - In the native app it also **unregisters any service worker and clears its caches**: a
    Workbox precache would keep serving the old files after a live update.
- **Web/PWA:** `registerType: 'prompt'`, `injectRegister: false`. `AppUpdatePrompt` registers the
  SW (`virtual:pwa-register`) and shows a "New version available · Refresh" pill. `sw.ts` no
  longer calls `skipWaiting()` on install; it waits for `SKIP_WAITING` from the Refresh tap, and
  `clients.claim()` moved into `activate`. The first install still activates at once.
- **Publish guards:**
  - Refuses an existing version.
  - Refuses a `dist/` not built with that version, since every device would then roll back.
  - Refuses a build that talks to `http://localhost:8000` (override: `--allow-dev-api`).
  - Refuses symlinks.
  - Keygen refuses to write inside the repo and never overwrites.
  - Files are written first and `latest.json` is renamed atomically last.
  - Only the newest 5 versions are kept.
- **Apple:** the Developer Program License Agreement §3.3.1(B) allows downloaded *interpreted*
  code "only so long as such code: (a) does not change the primary purpose of the Application
  by providing features or functionality that are inconsistent with the intended and advertised
  purpose of the Application (b) does not bypass signing, sandbox, or other security features of
  the OS". App Review Guideline 2.5.2 forbids downloaded code that "introduces or changes
  features or functionality"; JS in a WebView is the interpreted-code case covered above.
  - **Use live updates for fixes and tweaks to the food-ordering app, not new kinds of
    features.**
  - Anything that needs a new native plugin or permission goes through review anyway
    (`--min-native-version`).
  - Don't use it to unlock things hidden from App Review.
  - Sources: developer.apple.com/support/terms/apple-developer-program-license-agreement/
    and developer.apple.com/app-store/review/guidelines/ (§2.5.2, §4.7).
  - Capgo and Appflow work the same way: web layer only, apply on next launch, rollback when
    the app doesn't report ready within 10 s.
- **Tests:**
  - `scripts/tests/test_live_update.py` (16) covers publish, keygen and 44 envelope cases. It
    also compiles and runs the **Swift core** (`swiftc`, macOS) and the **Java core** (`javac`)
    against one set of Python-generated vectors. The Java side also checks the RFC 8032 Ed25519
    vectors and JDK-made signatures.
  - The vectors cover good/malicious envelopes, paths, native versions, URL rules, installing a
    real published bundle, refusing tampered/oversized/missing files, and 9 state-machine
    scenarios.
  - `npm test` in student-app runs `tests/liveUpdate.test.ts` (mocked plugin).
  - CI runs the Python tests with Java on Linux; Swift is skipped there. The prod smoke test
    checks `/bundles/` serving: 200, no-cache vs immutable, no listing, dot-dirs 404.
- **Verification status:** see HANDOFF. iOS: a full OTA cycle ran in the iOS 27.3 simulator
  (Debug build, loopback http). It covered download, verify, switch on relaunch, confirm,
  automatic rollback of a broken bundle, rejecting a tampered or wrongly signed bundle, and the
  reset on a new native build. It has NOT run on a physical iPhone, in a Release build, or over
  real https/Caddy. Android has not run anywhere; the glue only compiles against signature stubs.

## iOS Live Activity & widget

**BUILT (code complete; local Live Activity + widget need only the simulator; remote
push-to-update is built but OFF and blocked on the paid Apple Developer Program + one missing
Python dependency).** Un-blocks "Stage 3" of "Mobile app packaging" for everything that doesn't
need APNs.

- **What the student sees.** While an order is active: a Live Activity on the Lock Screen and in
  the Dynamic Island — restaurant name, order number, the step (placed → confirmed → on the way →
  delivered, drawn as the route-fill motif), "Ready around 19:40" / "Arriving ~19:55" (with a
  system-ticking countdown in the Dynamic Island) and the drop-off ("Krupp — Block A"). It ends on
  delivered (stays 30 min), refused / cancelled / expired (15 min). Tapping it opens the order.
  **Home Screen widget** (small + medium): the active order's status + ETA, otherwise
  "Order again from <last restaurant>" → that menu. Colours follow the design system
  (Navy surface, yellow pending, green confirmed/moving/delivered, red failed, Mobility Blue only
  on the "Open menu" CTA).
- **One definition of the content.** `apps/liveactivities/content.py` builds the attributes
  (`orderId`, `orderNumber`, `restaurantName`, `dropOff`) and content-state (`status`, `step`
  0–3 / −1 failed, `readyAt`, `etaAt`, `updatedAt`) from `apps/orders/eta.py`. The app gets them
  from `GET /api/live-activities/orders/<id>/` and hands them to ActivityKit unchanged; the APNs
  sender pushes the same JSON. Keys = Swift property names of `OrderActivityAttributes` /
  `OrderActivityContentState` (`ios/App/Shared/OrderActivityAttributes.swift`). **Times are Int
  Unix seconds, never `Date`**: Apple decodes `content-state` with a default `JSONDecoder`
  ("don't use custom encoding strategies"), which reads a `Date` as seconds since **2001** — a
  silent 31-year error. `ios/App/Checks/main.swift` pins that contract.
- **Local updates (work today, no paid account).** `useLiveActivity(order)` (one line in
  `OrderStatusScreen`) → `lib/liveActivity.ts` → `lib/liveActivityCore.ts`: on mount and on every
  status/ETA change from the existing WebSocket, re-fetch the snapshot and
  `startOrUpdateActivity` / `endActivity` + `updateWidget`. Calls are serialized; failures are
  logged, never thrown. No-op on web/Android (`Capacitor.getPlatform() === "ios"` and the plugin
  present). Activities started while the app is open keep the last state when it is closed —
  only remote push updates them then.
- **Native bridge** (`ios/App/App/LiveActivityPlugin.swift`, jsName `CUBLiveActivity`, a local
  app-target plugin registered in `CUBBridgeViewController.capacitorDidLoad()`; no SPM deps):
  `startOrUpdateActivity`, `endActivity`, `updateWidget`, `getPushToken`, event `pushToken`.
  Requests the activity with `pushType: .token` and silently falls back to a local-only activity
  when that fails (no Push Notifications entitlement). iOS < 16.2 / activities disabled → resolves
  `{supported|enabled: false}`.
- **Widget data** goes through the App Group `group.com.cubeats.student` (UserDefaults key
  `cubeats.widget.snapshot.v1`, `ios/App/Shared/WidgetShared.swift`): only what the widget shows,
  **never a token**; the widget has no network access to the API. An "active" order the app
  hasn't refreshed for 3 h is treated as gone (the widget can't refresh itself), and the timeline
  re-renders at that moment.
- **Deep links** `cubeats://open?path=/orders/12` (URL scheme in the app `Info.plist`): only
  `/restaurants`, `/restaurants/<id>`, `/orders/<id>`, `/history` are accepted
  (`DeepLink.path`); routed in-app by `DeepLinkRouter` (`history.pushState` + `popstate`, so React
  Router navigates without a reload; on cold start it waits for the web view). Other URLs still
  go to Capacitor's proxy.
- **Remote push-to-update (backend `apps/liveactivities/`).**
  - `POST /api/live-activities/orders/<id>/token/ {"token": "<hex>"}` (204) / `DELETE` — student
    token; same visibility as order detail (`orders.access`: own order or group member, else 404;
    401 without a token); 400 for a malformed token or an order that already ended; throttle
    `live_activity_token` 30/min per student. A new token replaces that student's previous one for
    the order (ActivityKit rotates them); ≤ `LIVE_ACTIVITY_MAX_TOKENS_PER_ORDER` (5) per order.
    The app only registers when the snapshot says `push_updates: true`.
  - **Storage:** `LiveActivityToken` — Fernet-encrypted token (the sender needs it back, so a hash
    alone can't work) + an HMAC-SHA256 digest for unique lookup. Keys from
    `LIVE_ACTIVITY_TOKEN_KEY` or HKDF(`SECRET_KEY`). Rows are deleted when the end event is sent
    (or would have been, even with sending disabled), on APNs 410 / `BadDeviceToken` /
    `Unregistered` / `DeviceTokenNotForTopic`, and when older than 12 h (purged on registration).
    Admin view is read-only and never shows the token.
  - **Sender:** `live_activities.schedule_order_update(order)` — one line next to each WS notify in
    `apps/orders/services.py` (`_apply_transition`: every status change, incl. dispatch, delivered,
    refusal, cancellation, sweep expiry; `adjust_ready_time`: "+10 min" / "Ready now"). Runs
    `on_commit` (a rolled-back transition sends nothing), best-effort (any exception logged, never
    raised). Payload `{"aps": {timestamp, event: "update"|"end", content-state, stale-date
    (ETA/now + 30 min) | dismissal-date, alert?}}`; alert only on out_for_delivery ("Out for
    delivery — head to Krupp — Block A"). Headers `apns-push-type: liveactivity`,
    `apns-topic: com.cubeats.student.push-type.liveactivity`, `apns-priority` 10 for status
    changes / end, **5 for ETA-only changes** (doesn't count against Apple's hourly budget),
    `apns-expiration` +1 h, `authorization: bearer <JWT>`. JWT = ES256 over
    `{"alg":"ES256","kid"}.{"iss": team, "iat"}` signed with the `.p8` key via `cryptography`
    (raw r‖s signature), cached 30 min (Apple: refresh between 20 and 60 min); a 403
    `ExpiredProviderToken`/`InvalidProviderToken` invalidates it and retries once. Payload capped
    at 4 KB. Driver GPS ticks deliberately don't push (budget); the device-side countdown covers
    it, and the open app updates from the WebSocket.
  - **HTTP/2:** APNs requires it. Nothing installed can do it: `httpx2` is in the lock only as a
    transitive dependency of `anthropic`, and without `h2` it speaks HTTP/1.1 only. So the network
    part sits behind `apns.ApnsTransport`; `Http2Transport` (httpx `http2=True`) is written but
    `get_transport()` returns None (WARNING log) until **`httpx[http2]`** (brings `h2`, `hpack`,
    `hyperframe`) is added to `requirements.txt` and the lock regenerated. A test
    (`test_this_environment_has_no_http2_stack`) flags when that changes.
  - **Off by default:** nothing is sent unless `LIVE_ACTIVITY_PUSH_ENABLED=true` and
    `APNS_KEY_ID`, `APNS_TEAM_ID`, `APNS_AUTH_KEY` | `APNS_AUTH_KEY_PATH` are set (and the HTTP/2
    client exists); otherwise one INFO log line per change ("Live Activity push disabled: …"). A
    bad key logs at ERROR. `APNS_USE_SANDBOX` (default true) picks `api.sandbox.push.apple.com`
    vs `api.push.apple.com`. Settings block at the end of `config/settings.py`; `.env.example`.
- **Xcode project.** New target `CUBEatsWidgetExtension` (bundle id
  `com.cubeats.student.CUBEatsWidget`, iOS 16.2, `CUBEatsWidget/Info.plist` with
  `com.apple.widgetkit-extension`) embedded in the app ("Embed Foundation Extensions"), App Group
  entitlement on both targets (`App/App.entitlements`, `CUBEatsWidget/CUBEatsWidget.entitlements`),
  `NSSupportsLiveActivities = YES` + the `cubeats` URL scheme in the app `Info.plist`. The app's
  deployment target stays 15.0 (all ActivityKit code is `#available`-guarded). The pbxproj was
  edited by hand (IDs prefixed `CB…`) and **builds with `xcodebuild`** (Debug + Release,
  simulator, zero warnings). **Fallback** if Xcode ever refuses the target: delete the
  `CUBEatsWidgetExtension` target, File → New → Target → Widget Extension (name
  `CUBEatsWidget`, "Include Live Activity" on, embed in App), delete the generated Swift files,
  add `CUBEatsWidget/*.swift` + `Shared/*.swift` to it (and `Shared/*.swift` to App), set the
  deployment target to 16.2, and add the App Groups capability with `group.com.cubeats.student`
  to both targets. `Package.resolved` now pins capacitor-swift-pm 8.7.2 (it was stale at 8.5.0
  while `Package.swift` already said exact 8.7.2).
- **Account limits.** Local Live Activities and the widget work in the **simulator with no paid
  account** (Xcode signs simulator builds locally; App Groups are honoured there). **Push-to-update
  (and installing on a real iPhone with push) needs the paid Apple Developer Program** ($99/yr,
  on hold): the Push Notifications capability, an APNs auth key, and a real device or a
  simulator on Apple silicon/T2 for push testing. Whether a free personal team may sign the App
  Group capability for a real device was not verifiable here — if Xcode refuses, the widget then
  only ever shows its empty state on device (the Live Activity is unaffected).
- **Simulator demo (DEBUG builds only):** `xcrun simctl launch booted com.cubeats.student
  -CUBDemoLiveActivity` starts a demo activity + widget snapshot and walks placed → confirmed →
  on the way (8 s apart); `-CUBDemoEnd` ends it as delivered (widget → "Order again").
  `-CUBOpenPath /orders/<id>` opens a route through the same allowlisted deep-link router (the
  simulator's `simctl openurl` shows an "Open in CUB Eats?" prompt that can't be tapped headless).
  Use the device UDID, not `booted`, if several simulators run.
- **Verified live (Xcode, iOS 27.3 simulator, iPhone 17 Pro):** `xcodebuild -scheme App -sdk
  iphonesimulator` Debug + Release build with zero warnings (appex embedded, MinimumOS 16.2, App
  Group in both targets' entitlements). Against a real local backend (own DB): the tracking
  screen started the activity from the app (snapshot endpoint 200); the Dynamic Island showed
  placed (yellow clock) → accepted with 20 min (frying pan + countdown matching the ETA) → dispatch
  while the screen was open (WS event → re-sync → walking figure + countdown) → delivered
  (activity ended, island empty); the App Group snapshot went from the active order to
  `{"lastRestaurant":{"name":"Wok This Way",...}}`. **Not verified:** Lock Screen and expanded
  island (need a lock / long-press), adding the widget to the Home Screen (needs taps — widget data
  checked only via the App Group plist), remote APNs push, a real device.
- **Tests.**
  - Backend `apps/liveactivities/tests/test_live_activities.py` (48): registration (encrypted
    at rest, digest, normalisation, idempotent, rotation, 401 anonymous/garbage/restaurant
    token, 404 other student/unknown order, group member allowed, invalid tokens, ended order
    400, delete, per-order cap, purge, throttle 429); snapshot (fields, ETA in Unix seconds from
    `eta.py`, scoping, failed step, long custom address); JWT (header/claims, raw 64-byte
    signature verified with the public key and with PyJWT independently, 30-min cache + refresh,
    non-P-256/garbage keys rejected, escaped-newline PEM); headers/hosts; payload vs Apple's
    fields (update + stale-date, end + dismissal-date for all 4 terminal states, alert, 4 KB
    cap); sending (after commit only, nothing on rollback, priority 10 vs 5, alert on dispatch,
    end deletes tokens, 410/BadDeviceToken cleanup, 500 kept + logged, expired provider token
    retried once, network error / bug never breaks the transition, undecryptable token dropped,
    production host); disabled by default (log line, no requests, missing/invalid key, cleanup
    still happens, no HTTP/2 client).
  - JS `frontend/student-app/tests/liveActivity.test.ts` (14, `npm test` = `node --test`, Node 24
    strips types — no test dependency): mocked plugin; start/update args + stale date, widget
    payloads, token registration paths (start result, `getPushToken`, rotation event, not when
    push is off, not after end), end for each terminal status with the right dismissal,
    serialization, errors swallowed, listener disposal.
  - Swift `ios/App/Checks/run_checks.sh`: `swiftc -parse` on every file; type-check of the widget
    extension against the iOS 16.2 simulator SDK and of the app sources against a Capacitor API
    stub; a macOS-run harness for the JSON contract (APNs body, JS-bridged doubles → Int, nulls),
    the App Group store, the 3-hour rule and the deep-link allowlist (incl. traversal /
    `javascript:` / quote-injection attempts); `plutil -lint` on all plists; a pbxproj
    consistency script (no dangling or duplicate IDs, every file exists, every Swift file
    compiled by the right target(s), extension embedded + depended on, deployment target ≥ 16.2).
- **Sources relied on (read-only):** Apple — "Starting and updating Live Activities with
  ActivityKit push notifications" (headers, topic suffix, `timestamp`/`event`/`content-state`/
  `stale-date`/`dismissal-date`/`alert`, default-decoder rule, priority 5 vs 10 budget),
  "Displaying live data with Live Activities" (8 h limit, 4 KB, `NSSupportsLiveActivities`, UI in
  the widget extension), "Establishing a token-based connection to APNs" (ES256 JWT, `kid`/`iss`/
  `iat`, 20–60 min refresh), "Sending notification requests to APNs" (HTTP/2, hosts,
  `apns-expiration`, `apns-id`), "Handling notification responses from APNs" (410, reasons);
  Capacitor "Custom Native iOS Code" (`CAPBridgedPlugin`, `registerPluginInstance` in
  `capacitorDidLoad`, `registerPlugin`).
- **Open decisions:** alert only on dispatch (not on accept/delivered, to avoid noise next to the
  existing pushes); dismissal 30/15 min; no push-to-start (iOS 17.2+, would need a push-to-start
  token per device); the widget can be stale while the app is closed (no token by design);
  stale-date = ETA + 30 min; APNs calls are synchronous in the request thread like web push
  (≤ 5 tokens × 10 s timeout) — move to the sweeper/a queue if it ever matters.
