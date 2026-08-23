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

The fixed colleges below, each with 1 or more drop points, **plus a custom (geocoded) location —
see the dedicated "Custom student location" section below for that un-defer.** Uses **Leaflet.js +
OpenStreetMap tiles** — no API key, no billing account required (unlike Google Maps). If usage ever
scales well beyond campus, OSM's own tile servers ask for reasonable request volume; swapping to a
dedicated free-tier tile provider (MapTiler, Stadia Maps) at that point is a one-line tile-URL
config change, not a rewrite.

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

## Custom student location

**Stage 1 — DONE (geocoding infrastructure + the picker UI only; downstream display polish is
Stage 2).** Un-defers the original "no free-text other address" MVP decision (see the Location
picker section above) — a student can now search a real address or drop/drag a pin, in addition to
the fixed college/block picker, which is unchanged and still the primary path.

- **Geocoding: Photon** (`photon.komoot.io`) — free, no API key, purpose-built for autocomplete
  (unlike raw Nominatim, which asks callers not to hit it for live type-ahead). Same escape-hatch
  flag already used for OSM tiles: a public free-tier service, fine for now, swap to a dedicated/
  self-hosted instance later if usage scales well beyond campus. Two uses, both called directly from
  the browser (no backend proxy, same posture as Leaflet's own tile fetches): forward search
  (type-ahead, debounced 300ms, biased toward campus via Photon's `lat`/`lon` params without being
  restricted to it) and reverse geocoding (pin position → human-readable label). `lib/photon.ts`
  builds a short label from whichever of Photon's address parts are actually present (it has no
  single "formatted address" field).
- **Data model**: `Order.drop_point` is now nullable; `custom_lat`/`custom_lng`/`custom_address`
  added alongside. Exactly one of `drop_point` OR the `custom_*` fields is ever set, never both —
  same discriminated-choice pattern already established by `OrderItem`'s `menu_item` vs `bundle`
  (enforced at the serializer layer, not a DB `CheckConstraint`, matching that precedent exactly).
- **Geofencing — 15km from the campus centroid, enforced both sides.** `CAMPUS_CENTER_LAT`/
  `CAMPUS_CENTER_LNG` (settings, default `53.1673`/`8.6547`) is the same point already hardcoded as
  `CampusMap.tsx`'s `CAMPUS_CENTER` (verified: it's the real centroid of the 4 colleges' own anchor
  points) — kept as its own setting rather than a shared config file so the two can't silently drift
  without at least being a deliberate edit in both places. `MAX_CUSTOM_LOCATION_DISTANCE_KM` default
  `15`. Server-side (`OrderCreateSerializer.validate`, via a new `apps/locations/geo.py:haversine_km`
  — a plain-Python mirror of the frontend's existing `lib/geo.ts:haversineDistanceMeters`, no geopy/
  GDAL dependency) is the **authoritative** check — never trusts the client's own distance math,
  same posture as Stripe amount verification elsewhere in this codebase. Client-side
  (`lib/geo.ts:MAX_CUSTOM_LOCATION_DISTANCE_KM`) is purely immediate UX feedback, both in the search
  dropdown (rejects a too-far suggestion inline, no navigation) and the pin-drop confirmation sheet
  (disables "Use this location").
- **Real bug found and fixed during live verification, not theoretical**: placing an order with a
  real Photon-geocoded coordinate failed outright — `{"custom_lat": ["Ensure that there are no more
  than 6 decimal places."]}` — even though 53.1673-style 6-decimal precision was exactly what the
  model stores. Photon routinely returns 7 decimal places (e.g. `53.0831456`), and DRF's
  `DecimalField.validate_precision()` in the installed DRF version (3.17.2) unconditionally *rejects*
  excess precision — its `rounding` constructor kwarg only affects a later `quantize()` step that
  never runs once `validate_precision` has already failed, so passing `rounding=` doesn't fix this on
  its own (confirmed by reading DRF's own source before landing the real fix). Fixed by widening the
  *input* fields' precision (`max_digits=11, decimal_places=8`, generous enough that no real
  geocoder response gets rejected) and explicitly `Decimal.quantize()`-rounding to the model's actual
  6-place precision once in `OrderCreateSerializer.validate()`, before the geofence check and before
  it's persisted — one rounding point, not one per downstream read site. Caught live via a real
  order-placement call with a real Photon coordinate, not by inspection; hard-rejecting a real, valid
  geocoded address would have broken the ordinary happy path, not just an edge case.
- **Explicitly NOT in this stage** (per the request that scoped it): downstream *display* polish for
  a custom-location order on the dashboard's order cards, the driver app's college-grouped/color-
  coded/block-sorted list, and the tracking screen's map treatment — those stay Stage 2. This stage
  only guarantees those surfaces don't *crash* on a null `drop_point`: `_serialize_order()`
  (`apps/orders/realtime.py`, the WS "new order" push) and `update_driver_location()`
  (`apps/orders/services.py`, the route-line broadcast — falls back to `custom_lat`/`custom_lng` when
  an active order has no `drop_point`) both needed explicit null-guards, since they read
  `order.drop_point.X` directly rather than through DRF's field-level serialization (which already
  degrades a null nested serializer field to `null` automatically, with no code needed). The
  restaurant dashboard's `OrderCard`, the driver app's `OrderCard` + `OrdersScreen.groupByCollege`
  (buckets orderless-college orders into a sentinel "Custom locations" group, `collegeId: -1`, so
  the existing college-keyed `Map` doesn't collide), and the student tracking screen all fall back to
  plain address text — functional, not (yet) styled as its own distinct treatment.
- **Picker UI** (`LocationPickerScreen.tsx`, `CampusMap.tsx`) — extends the existing drop-off step,
  doesn't replace the college picker: a search field above the map (type-ahead dropdown, selecting a
  suggestion commits immediately and continues to checkout — same "tap and go" feel as a single-point
  college); tapping empty map space drops a pin (`CampusMap` gained `customPin`/`onMapClick`/
  `onCustomPinDrag` props via `react-leaflet`'s `useMapEvents`), draggable afterward, both paths
  converging on a `Sheet`-based "Use this location?" confirmation showing the (loading, then
  resolved) reverse-geocoded address, a distance warning if over the geofence, and a confirm action.
  `LocationContext`'s `SelectedLocation` became a discriminated union (`CollegeLocation |
  CustomLocation`) — `selectCollege()`/`selectCustom()` replace the old single `select()`, and
  `locationLabel()`/`locationColor()` helpers (custom locations get a plain Navy pin, never a college
  color — CLAUDE.md's color-quarantine rule) are shared by `Layout`'s header chip and `CheckoutScreen`
  so the two can't render inconsistently.
- **Verified live, end-to-end, nothing mocked**: real Photon forward search for "Bremen Hauptbahnhof"
  and "Krupp" both returned real suggestions and correctly routed to Checkout with the picked
  address; a real map click dropped a pin that reverse-geocoded to a real address ("Student Activity
  Center, College Ring, Stadtgebiet Bremen, Germany") and the confirmation sheet worked. Placed a
  real order with a real Photon coordinate via a genuinely confirmed Stripe PaymentIntent (this is
  where the decimal-precision bug above was caught and fixed live) and confirmed it rendered
  correctly — `drop_point: null`, correct rounded `custom_lat`/`custom_lng`/`custom_address` — on the
  restaurant dashboard's Queue tab and the student's tracking screen, both without crashing. Verified
  the 15km rejection two ways: a crafted `curl` request straight at `POST /api/orders/` with a
  Hamburg coordinate (~99km) got a clean 400 with `"That location is 98.6 km from campus — must be
  within 15 km."`, and the picker's own search UI for "Hamburg Hauptbahnhof" showed the client-side
  equivalent inline ("That's 99.4 km from campus…") without navigating away. All test data (the
  order, a temporary test student/session) cleaned up after verification. Backend checks
  (`manage.py check`, `makemigrations --check`) and all three frontend builds (`tsc -b` + `vite
  build` for student-app, restaurant-dashboard, and driver-app) clean throughout.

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

## Restaurant dashboard multi-language support (German/Turkish/Arabic/English)

**DONE.** Scoped deliberately to the restaurant dashboard only — a distinct decision from the
earlier "no multi-language" call for the student app (see the Feature ideas roundup section below),
which was reasoned around Constructor being an English-only instruction university. Restaurant staff
are a different population entirely, so that reasoning doesn't transfer.

- **Library**: `react-i18next` + `i18next` (`frontend/restaurant-dashboard/src/i18n/`) — a real React
  i18n library, not an embedded Google Translate widget. That was explicitly ruled out per the
  request: Google Translate widgets rewrite text nodes directly in the DOM, which collides with
  React's own reconciliation and produces real `removeChild` crashes when React tries to update a
  node the widget has already mutated out from under it.
- **Every UI string extracted** across all 13 restaurant-dashboard screens/components (`DealForm`,
  `DealRow`, `DriverForm`, `DriverRow`, `DriverZone`, `MenuItemForm`, `MenuItemRow`, `OrderCard`,
  `RushHourAlertPanel`, `StatusChip`, `DashboardLayout`, `LoginScreen`, `QueueScreen`,
  `ManageScreen`) into `src/i18n/locales/{en,de,tr,ar}.json` — 120 keys, structurally identical
  across all four files (verified with a key-parity script before wiring anything up).
- **Two deliberate non-translations, flagged inline in the code, not oversights**: (1) the restaurant
  name and the "CUB Eats" brand/login title stay as literal proper nouns in every language — nothing
  to translate. (2) The refuse-reason preview ("Student will see: ...") and the rush-hour alert's
  default-message hint keep the *quoted portion* in literal English regardless of dashboard
  language — that's a preview of what the backend actually sends the student (`apps/orders/views.py`
  hardcodes those messages in English), so translating the preview would make it lie about what's
  actually being sent. Only the surrounding framing sentence is localized.
- **Pluralization**: i18next's `_one`/`_other` suffix convention, resolved per-language via
  `Intl.PluralRules` — used for "N orders assigned" (`DriverZone`) and "Sent to N students"
  (`RushHourAlertPanel`). **Real bug found and fixed during live verification, not theoretical**:
  Arabic's CLDR plural system has a `zero` category distinct from `one`/`other` (unlike English/
  German/Turkish, which only have `one`/`other`); the initial draft only defined `_one`/`_other` for
  Arabic, so a driver zone at its normal starting count of 0 orders had no matching Arabic key,
  i18next fell through to `fallbackLng: "en"`, *also* found no `_zero` key there, and finally
  resolved against English's `_other` — silently rendering the raw English string "0 orders
  assigned" inside an otherwise-Arabic UI. Fixed by adding full CLDR plural coverage
  (`_zero`/`_one`/`_two`/`_few`/`_many`/`_other`) for both pluralized keys in `ar.json` specifically
  (the other three languages only ever resolve to `one`/`other`, so they didn't need the extra
  categories). This was a genuine cross-language-fallback bug, not a translation-quality gap, so it
  was fixed outright rather than left for native-speaker review.
- **Language switcher**: `LanguageSwitcher.tsx`, a native `<select>` in `DashboardLayout`'s header
  (reachable from both Queue and Manage, since the header is shared) — deliberately not a custom
  dropdown, since a native select mirrors correctly under RTL for free and needs no extra a11y work
  for a 4-option utility control. Languages are labeled by endonym ("English", "Deutsch", "Türkçe",
  "العربية"), not translated into the current UI language — standard convention for language
  pickers, so a reader can find their language without already reading the current one. Choice
  persists in `localStorage`; no browser-language auto-detection on first visit (defaults to
  English) — deliberately predictable rather than surprising staff with whatever their OS reports.
- **Real RTL layout, not just translated strings** — the explicit ask, verified live, not assumed:
  `i18n/index.ts` sets `document.documentElement.dir`/`lang` on init and on every `languageChanged`
  event (via `i18n.dir(language)`), which is what actually flips CSS logical-property flow and
  Tailwind's built-in `rtl:`/`ltr:` variants. Most of the dashboard's layout mirrors for free once
  `dir="rtl"` is set — Flexbox's `row` main axis and CSS Grid's column placement both reverse
  automatically per the CSS spec when the containing block's `direction` is RTL, which covers the
  Queue tab's 3-region layout, the driver drag-and-drop zones, and every `flex justify-between` row
  in the app (order cards, form button pairs, section headers) with zero extra code. What does
  **not** auto-mirror, and needed explicit fixes: the open/closed toggle's `pl-1 pr-3` asymmetric
  padding → converted to logical `ps-1 pe-3`; the toggle-switch thumb's `translate-x-5` transform
  (used by both the open/closed toggle and the shared `Switch` primitive, so one fix covered driver-
  active and menu-item-availability toggles too) → paired with `rtl:-translate-x-5` so the thumb
  slides the correct physical direction in both modes; the file-upload button's `file:mr-3` → logical
  `file:me-3`. No `absolute`/`fixed`-positioned elements exist in this app (checked directly), so
  there was nothing else physical-offset-based to convert.
- **Translations are machine-drafted, explicitly flagged, not final**: German, Turkish, and Arabic
  content was drafted directly (not sourced from a translation API) as a first pass, matching the
  session's own framing that these need native-speaker review before real restaurant staff see them
  — **especially Arabic**, where register/tone matters more for a professional context than the
  literal correctness a machine draft can get right. One nuance surfaced during verification worth a
  native speaker's eye specifically: mixed Latin/Arabic strings (e.g. "Krupp — مبنى B", a German
  college name + Arabic "block" word + Latin block letter) render via the Unicode bidi algorithm in
  a way that's visually correct per spec but can look unintuitive to a first-time reader — a native
  speaker may prefer restructuring the phrase order or adding explicit directional marks, which is a
  content/typography call, not a code bug.
- **Verified live, end-to-end, nothing mocked**: real order, driver, and deal data created via
  Django shell, dashboard logged in via a real magic-link token. Switched through all 4 languages
  live (no reload) via the header selector: confirmed every screen's strings correctly localize
  (Queue's 3 regions + card + driver zones, Manage's Status/Rush-hour/Deals/Drivers/Menu-items
  sections, the DealForm's dropdown/date-labels/checkbox), confirmed real interpolated data (order
  numbers, prices, dates, percentages, driver/item names) renders correctly inside the translated
  strings, confirmed the deliberately-untranslated backend-literal previews stay in English inside
  otherwise-translated sentences, and confirmed zero console errors switching between any pair of
  languages. Arabic RTL specifically verified as *real* layout mirroring, not just text direction:
  header (logo right, nav+switcher+logout left), order cards (status chip and price both flip
  sides), Accept/Refuse button order swaps, the open/closed toggle's thumb slides the correct
  direction, and the New Deal form's dropdown/Save-Cancel button pair both mirror correctly. Found
  and fixed the Arabic zero-plural bug (above) during this same pass. All test data cleaned up
  after verification. `tsc -b` and `vite build` both clean throughout.

## Live-tracking ETA + straight-line route line

**DONE.** Adds to the Stage 4 driver GPS live tracking already built — an ETA and a route line on
top of the existing driver/drop-off markers, both recalculating live as the driver's position
updates over the same WebSocket connection.

- **ETA — client-side, haversine, no routing API** (`frontend/student-app/src/lib/geo.ts`,
  new file). `haversineDistanceMeters()` is straight-line ("as the crow flies") distance, matching
  this project's consistent avoidance of paid mapping services (same reasoning as the original
  Leaflet/OSM-over-Google-Maps decision). **Assumed speed: 12 km/h**, a deliberate blend between
  walking (~5 km/h) and biking/scooter (~15-20 km/h) — the driver flow doesn't record which mode a
  given driver actually uses, so this sits between the two extremes rather than defaulting to
  either, so the estimate doesn't systematically over- or under-shoot depending on the driver's
  real mode. Computed purely client-side (no backend round-trip) since it's already exactly the
  kind of preview-only estimate this project's `computeDiscountCents()` precedent established —
  safe here for the same reason: nothing about ETA display needs server authority. Displayed as
  `"~N min away"` (`formatEta()`), floored at 1 so a driver right on top of the drop-off never
  reads as `"~0 min away"` (which would misleadingly suggest already-arrived) — matches the
  project's honest-copy principle (same spirit as the refund failure-state copy, the original
  no-fake-ETA reasoning itself).
- **Where it renders**: inside `OutForDeliveryBanner` (new optional `etaLabel` prop), right below
  the existing "Head to X now" line — the one banner CLAUDE.md already calls out for real visual
  weight, so the ETA lives with it rather than as a separate element. Recomputed on every render
  from `driverPosition`/`dropOffPosition` (both already in `OrderStatusScreen`'s state) — no extra
  effect or state needed, and it disappears automatically whenever the banner does, since both are
  gated on the same `order.status === "out_for_delivery"` check.
- **Scoped to the student's own tracking screen only, not the restaurant dashboard's live-drivers
  map — a deliberate decision, flagged**: a single driver can be batch-dispatched with several
  simultaneous orders, each with its own drop-off, so there's no single "the" ETA number to show
  next to a driver pin on that map without arbitrarily picking one order among a batch. The
  student's own screen has exactly one relevant drop-off, which is what makes a single ETA number
  meaningful there.
- **Route line — both maps**: a dashed Mobility Blue polyline between the driver's live position
  and the drop-off point, using react-leaflet's `Polyline` (no new dependency, same package already
  in both apps). Dashed, not solid — a deliberate visual cue on its own that this is a straight-line
  estimate, not a real street-following route, consistent with the "no external routing API" scope
  decision. Mobility Blue matches the driver marker's own color (CLAUDE.md's rule: reserved for
  "anything genuinely in motion," which a live route literally is).
  - **Student app** (`DriverMap.tsx`): one line between the existing driver/drop-off markers,
    only rendered once `driverPosition` is non-null (same gate the driver marker itself already
    used).
  - **Restaurant dashboard** (`DriversMap.tsx`): needed a real backend change, not just a frontend
    one — a driver's dashboard pin previously carried no drop-off coordinates at all. `DriverPin`
    gained `dropPoints: {lat, lng}[]` (a list, not a single point — a batch-dispatched driver can
    be heading to several drop-offs from one live position at once, so the map draws one dashed
    line + one Navy drop-off marker per active order, fanning out from the driver's single pin).
    `FitBounds` extended to include every drop point in its bounds calculation too, so the driver
    and all their active destinations stay framed together.
- **Backend — extending the existing broadcast, not a new endpoint**: `update_driver_location()`
  (`apps/orders/services.py`) now `select_related("drop_point")` on the driver's active orders (one
  query, not N+1) and resolves each one's coordinates; `notify_driver_location()`
  (`apps/orders/realtime.py`) gained a `drop_points` parameter threaded straight into the existing
  `driver.location` WS payload. Kept `realtime.py` itself query-free on principle — that module's
  established convention is "given already-known state, broadcast it," never look anything up
  itself — so the extra query lives in `services.py`, which already had the order list in hand. A
  student's own tracking screen receives the same `drop_points` field in its payload too (harmless,
  simply unused there — it already has its own single order's drop-off client-side).
- **Verified live, end-to-end, nothing mocked**: real order/driver/student created via Django shell,
  driven through `out_for_delivery` via the real dashboard-token API calls. Sent a sequence of real
  position updates via the actual driver-authenticated `POST /api/driver/location/` endpoint at
  decreasing distances from the real drop-off point and confirmed the ETA text genuinely decreased
  through distinct values — `"~4 min away"` → `"~3 min away"` → `"~1 min away"` (the first number
  matching this task's own example exactly, not cherry-picked) — live on the student's tracking
  screen with zero reload. Confirmed via direct DOM inspection (not just visual screenshots, which a
  small map crop can make ambiguous) that both the student's map and the restaurant dashboard's live
  map each rendered exactly one dashed Mobility-Blue `<path>` and two markers, and that the
  dashboard's route/marker tracked the driver's position correctly across multiple position updates
  in the same live session. Marked the order delivered via the real driver-authenticated endpoint,
  confirmed a further location POST correctly returned `{"stored": false}` (broadcast stopped, this
  is Stage 4's existing off-duty gate, not new behavior), and confirmed the map/banner/ETA all
  disappeared together on the student's screen. Backend checks (`manage.py check`,
  `makemigrations --check`) and both frontend builds (`tsc -b` + `vite build`) clean throughout. One
  real 403 observed mid-verification was chased down and confirmed to be an artifact of the test
  setup itself (a stale pre-auth request fired before the test session token was injected into
  localStorage), not a real bug — reproduced the same request directly against the backend with the
  real token and confirmed a clean 200. All test data cleaned up after verification.

## Driver app — "Open in Google Maps" button

**DONE.** Adds a directions deep link alongside the existing Call button on each driver-app order
card, so a driver can hand off navigation to Google Maps instead of finding the address themselves.

- **Plain deep link, not the Maps JS API/SDK** — `https://www.google.com/maps/dir/?api=1&destination=
  {lat},{lng}`, no API key or billing account, same "avoid a paid mapping service unless genuinely
  needed" posture as this project's Leaflet/OSM choice elsewhere. On mobile this typically prompts to
  open the native Google Maps app if installed, otherwise falls back to Maps in the browser.
  `target="_blank" rel="noopener noreferrer"` so the handoff never unloads the driver app itself.
- **Works for both drop-off kinds with zero branching beyond picking whichever coordinates the order
  actually has** — a fixed college drop point or a custom student-pinned location (see "Custom
  student location" section above) both already resolve to a lat/lng. Backend: `DriverDropPointSerializer`
  (`apps/orders/serializers.py`) gained `lat`/`lng` fields (were previously only exposed via the
  student-facing `DropPointSummarySerializer`) — static, already-public campus coordinates, harmless
  to add. Frontend (`OrderCard.tsx`): `destinationLat`/`destinationLng` resolve as
  `order.drop_point?.lat ?? order.custom_lat` (and the `lng` equivalent); the button renders only
  when a resolved pair exists.
- **Placement — Navy, not Mobility Blue**: sits next to the existing Call button, same `w-16 h-16`
  icon-button sizing. Colored Navy rather than Mobility Blue deliberately — CLAUDE.md reserves
  Mobility Blue for the primary CTA per screen and genuinely-in-motion elements (live tracking/map
  accents), neither of which a static secondary action button is; Delivered remains this screen's
  one Mobility-Blue-eligible primary action, and stays on its own full-width Healthy Green button
  (a separate flagged exception, pre-existing).
- **Real layout bug found and fixed during live verification, not theoretical**: initially added as
  a third item in the same `flex gap-2` row as the Call icon and the full-width Delivered button.
  At a 375px mobile viewport this overflowed the card — confirmed via `getBoundingClientRect()` that
  Delivered was rendering at its own unshrunk content width (~145px) rather than fitting the
  remaining ~207px of row space. Root cause: Tailwind's `w-full` (literal `width: 100%`) does not
  behave like `flex-1`/`flex-grow` for shrinking inside a flex row, and a flex item's automatic
  `min-width: auto` defaults to its content's natural unwrapped size, blocking shrink below that
  even with implicit `flex-shrink: 1`. First fix attempt (wrapping the button in `flex-1 min-w-0`)
  resolved the overflow but made "Delivered"'s own text illegibly truncated — a real usability
  regression given this app's large-tap-target, one-handed-use design principle (CLAUDE.md's Driver
  flow Stage 3). Final fix: restructured into two rows — Call + Maps icons on top, full-width
  Delivered on its own row below — which sidesteps the flex-shrink fragility entirely rather than
  patching around it, and gives Delivered more visual weight than sharing a row with two icons ever
  did. Both icon `<a>` elements gained an explicit `h-16` once they were no longer sized via
  `items-stretch` against the tall Delivered button in a shared row.
- **Verified live, end-to-end, nothing mocked**: a real driver, student, and two real orders (one on
  a fixed college drop point — Nordmetall, one on a custom geocoded location — Bremen Hauptbahnhof)
  taken through `place_order()` → `confirmed` → assigned → `batch_dispatch()` via direct backend
  calls, reaching the driver app's live `out_for_delivery` queue over the real WebSocket push.
  Confirmed via DOM inspection that both order cards render a correctly-constructed Maps link:
  `destination=53.083146,8.813542` for the custom-location order and `destination=53.168394,8.654155`
  for the Nordmetall order — the latter matching CLAUDE.md's own documented Nordmetall coordinates
  exactly. Visually confirmed the two-row layout fix renders "Delivered" fully legible on both cards
  with no truncation or overflow. The actual click-through to google.com could not be observed
  end-to-end in this sandboxed browser pane (a `target="_blank"` navigation to a real external
  domain hangs the same way this project's Stripe PCI-iframe and notification-permission checks
  already do — a tooling limitation, not an app defect) — proof standard matched to that same
  established precedent: the `href` construction itself was verified correct via direct DOM
  inspection rather than the click completing. `tsc -b` and `vite build` both clean for
  `frontend/driver-app`; `manage.py check` clean for the backend serializer change. All test data
  (2 orders, 1 driver, 1 student) cleaned up after verification.

## Two real bugs from friend testing (student-app)

**DONE, both fixed.** Surfaced by a friend actually using the tunneled student app rather than
internal testing — see the tunnel-testing note elsewhere in this file.

**Bug 1 — refusal message never reached the student.** `OrderStatusScreen`'s `refused` screen always
showed only the generic "The restaurant couldn't take this order" line — never the restaurant's own
reason, never the fixed "Please place a new order :)" append (see the dashboard's `RefuseOrderView`,
which composes and stores this correctly). Root cause, confirmed by tracing every layer rather than
guessing: the composed message was written to `OrderStatusEvent.reason` (the audit log) and nowhere
else — `OrderDetailSerializer` (the student's own `GET /api/orders/<id>/`, used both for the initial
fetch and as the WS reconnect re-fetch) had no field for it at all, and the `order.status_changed` WS
payload (`realtime.notify_status_changed`) never carried it either. Confirmed via `git log` that this
was never wired up in any commit — not a regression from any of the several features that have since
touched this screen (cancel, refund copy, the 4th delivered waypoint, ETA/route line), a genuine gap
since the feature first shipped.

- Fix: new `Order.decline_message` field — a denormalized copy of the composed refusal message, same
  "`OrderStatusEvent` is the source of truth, `Order` carries cheap-read copies" pattern already used
  for the status timestamp fields. Set in `services._apply_transition` whenever a non-empty `reason`
  is passed (only ever true for a refusal today, per `RefuseOrderView`, but the field/logic stays
  generic rather than gated on `to_status == REFUSED` specifically). Added to
  `OrderDetailSerializer.Meta.fields` (fixes the initial fetch and reconnect re-fetch; inherited by
  `OrderDashboardSerializer`) and to `notify_status_changed`'s WS payload (fixes the live push).
  `OrderStatusScreen`'s `refused` block now renders `order.decline_message`, falling back to the old
  generic line only if a restaurant somehow left the reason blank.
- Verified live, end-to-end, nothing mocked: real order placed with a genuinely confirmed Stripe test
  PaymentIntent, watched on the actual `OrderStatusScreen` in-browser, then refused via a real
  `POST /api/orders/<id>/refuse/` call with reason `"Out of chicken doner tonight, sorry!"` — the
  screen updated live over the existing WebSocket with zero reload, rendering the exact composed
  string `"Out of chicken doner tonight, sorry! Please place a new order :)"` alongside the correct
  refund-outcome copy (`refund_status` was already reaching the screen correctly; audited, not just
  assumed). Test order/student cleaned up after. `manage.py check` / `makemigrations --check` clean;
  new migration `0010_order_decline_message`.

**Bug 2 — custom-location orders: a real CSS bug and a real payment-adjacent bug, not one issue.**

(a) *Suggestion dropdown behind the map.* The Photon search-suggestion dropdown already had `z-20`,
but rendered behind the Leaflet map anyway. Root cause: Leaflet's internal panes (tiles/markers/
popups) carry their own z-index up to 600-700; the map's wrapping `Card` was `position: relative`
with no explicit z-index, which does *not* establish a new stacking context on its own (position
alone doesn't — position + z-index does), so those high internal z-index values were being compared
directly against the sibling dropdown in the shared ancestor context, and winning. Fixed by adding
`isolate` to the map's `Card` — scopes all of Leaflet's internal stacking inside that container, so
it can never outrank a sibling regardless of how high any internal Leaflet z-index goes. Verified live
via `elementFromPoint()` at the dropdown's real screen coordinates: returns the suggestion `<button>`
itself, confirmed even though the Leaflet map pane underneath sits at z-index 400 — not just a visual
screenshot check.

(b) *Placing an order after a real pin-drop failed post-payment, surfaced as if the card was
declined.* Reproduced live (not assumed) via a real Stripe test PaymentIntent confirmed with
`pm_card_visa`, then a real `POST /api/orders/` — a payload shaped exactly like Photon's search
results (already-fixed ~7-decimal-place case) succeeded; a payload shaped like a raw Leaflet pin-drop
coordinate (`Marker.getLatLng()` — a genuine IEEE float with 15+ significant digits once
stringified, e.g. `53.083145612345678`) failed with `"Ensure that there are no more than 11 digits in
total."` This is a *second*, more severe case of the precision bug documented in the "Custom student
location" section above: that fix widened `custom_lat`/`custom_lng` to `max_digits=11,
decimal_places=8` to cover Photon's ~7 decimal places, but a raw Leaflet coordinate blows straight
past that ceiling too — and unlike the search-suggestion path, this happened *after* the student's
Stripe payment had already succeeded. Fixed properly this time rather than picking another arbitrary
ceiling: `custom_lat`/`custom_lng` switched from `DecimalField` to `FloatField` (no digit-count
validation of any kind, so no future coordinate source can retrigger this class of bug);
`validate()` converts to `Decimal` via `str()` first (not `Decimal(float)` directly, which would
convert the float's noisy exact binary representation instead of its human-readable value) before
quantizing down to the model's real 6-place storage precision, same as before. Verified live: the
same failing payload, replayed against the fixed backend with a real confirmed Stripe payment,
returns `201 Created` with `custom_lat` correctly rounded to `"53.083146"`.
**Also fixed regardless of root cause, per explicit instruction — the error message itself was
wrong**: even setting the precision bug aside, a `PlaceOrderView` validation failure reaching
`PaymentStep.tsx` (which runs strictly after `stripe.confirmPayment()` has already succeeded) was
shown as either a raw JSON blob (`api.ts`'s `ApiError` only ever read a top-level `body.detail`,
which DRF's default validation-error shape — `{field: ["message"]}` or `{non_field_errors:
["message"]}` — never has) or, for a non-`ApiError` failure, a merely-neutral "Payment succeeded but
placing the order failed" line that a rushed reader could still misread as payment-related. Fixed
both: `api.ts` now pulls the first real field-error message out of DRF's default shape instead of
dumping raw JSON (a systemic improvement, not just for this call site), and `PaymentStep.tsx`'s catch
block now unconditionally frames any post-payment placement failure as *"Your payment went through,
but we couldn't place the order (...). You won't be charged again — try again or contact support,"*
so it can never read as a card decline no matter what the underlying detail string says.

Both `frontend/student-app` build (`tsc -b` + `vite build`) and backend checks (`manage.py check`,
`makemigrations --check`) clean throughout.

## Rush hour alerts + Deals/Offers (new founder priority)

**The "rush hour alert" feature described in this section (immediate, no-discount push nudge) is
RETIRED — genuinely removed, not kept alongside anything.** It was a misunderstanding of the
original request from the start: what the founder actually meant was a scheduled discount window
with an announcement, i.e. "Happy Hour" — see the dedicated "Happy Hour" section further down for
the current, correct feature and its full detail. `RushHourAlertView`, `RushHourAlertSerializer`,
`RushHourAlertThrottle`, the `rush_hour_alert` throttle scope/`RUSH_HOUR_ALERTS_PER_DAY` env var, and
`RushHourAlertPanel` are all deleted from the codebase, not just hidden — `POST
/api/dashboard/rush-hour-alert/` now 404s. The rest of this section (the dashboard restructure,
Deals/Offers Stage 1/2) is kept below as the historical record of what actually shipped and when —
Deals/Offers itself (the `Deal` model, its dashboard UI, checkout auto-apply, the student-facing
banner) is untouched by the retirement and is exactly what Happy Hour now is.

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

**Bundling/combo pricing (e.g. "burger + fries + drink for €8") — DONE, un-deferred from this
paragraph's original flag.** See the dedicated "Bundle meals" section below for full detail —
confirmed exactly as predicted here: a separate `Bundle` model, architecturally distinct from
`Deal` (a Deal discounts whatever's in the cart; a Bundle is its own fixed-price sellable unit).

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

## Happy Hour (retires "Rush hour alert")

**DONE.** "Rush hour alert" (immediate, no-discount push nudge) is retired entirely — a genuine
misunderstanding of the founder's original request, not a feature kept alongside a new one. What the
founder actually meant from the start was **Happy Hour**: a scheduled time window with a discount,
announced via push. That's exactly what the existing `Deal` model already was (`starts_at`/`ends_at`
+ `discount_type`/`discount_value` + an announce-on-create push mechanism, all built for the earlier
Deals/Offers stage — see that section above). This was a UI/naming consolidation, not a new system —
no new model, no new backend concept.

- **Retired, confirmed genuinely gone, not just hidden**: `RushHourAlertView`,
  `RushHourAlertSerializer`, `apps/restaurants/throttling.py`'s `RushHourAlertThrottle` (the whole
  file, since that throttle was its only content), the `rush_hour_alert` `DEFAULT_THROTTLE_RATES`
  scope entry and `RUSH_HOUR_ALERTS_PER_DAY` env var/`.env.example` entry, and the frontend's
  `RushHourAlertPanel.tsx` + its `ManageScreen` usage + `api.ts`'s `sendRushHourAlert`. Checked for
  other dependents before deleting: `Restaurant.is_authenticated` (added originally *for*
  `RushHourAlertThrottle`'s `UserRateThrottle`) is kept — it's genuine general DRF/Django
  compatibility infra, not rush-hour-specific, and nothing else currently needs it removed just
  because its original reason is gone. `POST /api/dashboard/rush-hour-alert/` now genuinely 404s,
  verified directly against the running server, not just removed from the UI.
- **The announcement push now carries the founder's actual framing**, which is the entire point of
  this change: `"Between {window}: {discount}!"` (e.g. `"Between 18:27–22:27: 20.00% off!"`) instead
  of generic "new deal!" copy. Two small new helpers in `apps/restaurants/views.py`:
  `_format_happy_hour_window()` (local-time `HH:MM–HH:MM` for the normal same-day case, falling back
  to a dated format if a deal happens to span midnight — `Deal` itself doesn't require same-day) and
  `_discount_label()` (the existing `"{value}% off"`/`"€{value} off"` formatting, matching the
  frontend's own `DealRow` formatting precedent). Notification title: `"{restaurant}: Happy Hour!"`.
- **UI reframing, deliberately just copy — no component/state renames**: the Manage tab's section
  header, empty state, form titles, and the announce checkbox all now say "Happy Hour" instead of
  "Deals & Offers"/"deal" — but `DealForm`, `DealRow`, `api.createDeal()`, the `Deal` type, etc. all
  keep their existing names. Renaming the underlying code to match would have been pure churn with
  no behavioral benefit; the model docstring itself now explains "this is also Happy Hour" for
  anyone reading the code fresh. Placeholder copy also changed from `"Title, e.g. Happy Hour"` to
  `"Title, e.g. 20% off lunch"` — redundant once the whole section is already titled "Happy Hour".
- **"Happy Hour" itself stays untranslated across all four dashboard languages** (English, German,
  Turkish, Arabic — including staying in Latin script inside the Arabic strings), the same treatment
  already given to the "CUB Eats" brand name — a deliberate, flagged choice, not an oversight, so
  restaurant staff and the founder can refer to the feature by one consistent name regardless of
  dashboard language. Verified all four `i18n/locales/*.json` files still have identical key sets
  after removing the `rushHourAlert` block from each (Arabic's extra CLDR plural-category keys under
  `driverZone.ordersAssigned_*`, from the earlier i18n work, are pre-existing and unrelated).
- **Everything about Deals/Offers itself is completely unchanged**: the one-active-deal-at-a-time
  constraint, `place_order()`'s auto-apply at checkout, the student-facing menu banner, the frozen
  `deal_title`/`discount_amount` snapshot on `Order` — none of it needed to change, because it
  already did exactly what Happy Hour needs. This section's only real changes are the retirement
  itself and the announcement copy.
- **Verified live, end-to-end, nothing mocked**: confirmed `POST /api/dashboard/rush-hour-alert/`
  genuinely 404s against the running server (not just removed from the UI). Created a real Happy
  Hour ("Afternoon Happy Hour", 20% off, an active same-day window) through the actual updated
  dashboard UI — first attempt's announce checkbox silently didn't register via a scripted
  `form_input` set (a sandbox/automation quirk, not a real bug — confirmed by reading the checkbox's
  own `.checked` DOM property before resubmitting with a real click), second attempt correctly
  returned `announced_to` in the response. Verified the *exact* announcement text the real code
  produces by calling the actual `_format_happy_hour_window()`/`_discount_label()` helpers against
  the real created `Deal` row (not reimplemented/guessed): `"Between 18:27–22:27: 20.00% off!"`,
  matching the founder's framing exactly. Confirmed the student-facing menu banner still renders the
  same real deal ("Afternoon Happy Hour — 20.00% off") unchanged. Confirmed checkout auto-apply is
  unchanged by calling the real `place_order()` service function directly: a genuine €6.50 item
  correctly discounted to €1.30 off (20%) during the deal's real active window. All test data (2
  deals across two attempts, 1 order, 1 student) cleaned up after verification. Backend checks
  (`manage.py check`, `makemigrations --check`) and the restaurant-dashboard build (`tsc -b` +
  `vite build`) clean throughout.

## Bundle meals

**DONE.** Un-defers the bundling/combo-pricing feature explicitly scoped out of the earlier
Deals/Offers work (see that section's flag above) — a fixed-price combo of a restaurant's own menu
items (e.g. "Burger + Fries + Drink — €8"), architecturally separate from `Deal`: a Deal discounts
whatever's already in the cart, a Bundle is its own sellable unit at a fixed combined price.

- **Data model** (`apps/restaurants/models.py`): `Bundle` (restaurant FK, name, `price`,
  `is_available`, real `ImageField` + legacy `image_url` — same pattern as `MenuItem`) and
  `BundleItem` (bundle FK, menu_item FK, quantity — the constituent set). `BundleItem.menu_item` is
  deliberately `on_delete=CASCADE`, not `SET_NULL`/`PROTECT`: a Bundle is a *live product
  definition*, not order history, so deleting a menu item that's part of a bundle just drops that
  constituent (staff can re-edit the bundle) — the same "always allowed, non-destructive to anything
  but itself" posture as deleting a menu item everywhere else in this app. Contrast with `OrderItem`
  below, which genuinely is historical data.
- **`OrderItem` extended, not replaced** — a line is either a plain menu item OR a bundle, never
  both (a bundle is one sellable unit; quantity multiplies the whole bundle, never its
  constituents). Added `bundle` (SET_NULL FK, reference-only, same pattern as `menu_item`),
  `is_bundle` (the actual discriminator — stays correct even after SET_NULL clears `bundle_id` on
  deletion, unlike checking `bundle_id is not None`), and `bundle_items_snapshot` (JSON list of
  `{name, quantity}` — the constituent freeze). Same audit-trail principle already used for
  `MenuItem`'s and `Deal`'s snapshots: a bundle later edited or deleted never retroactively changes
  a past order.
- **Backend — order placement**: `OrderItemInputSerializer` accepts `menu_item_id` OR `bundle_id`
  per line (mutually exclusive, validated); `OrderCreateSerializer.validate_items` resolves both
  against the restaurant's available items/bundles in one pass. `place_order()`'s `_build_order_item`
  helper branches on `isinstance(sellable, Bundle)` to snapshot correctly; a bundle's own price
  counts toward the same food subtotal a Happy Hour deal discounts, no special-casing needed there.
- **Backend — dashboard CRUD**: `DashboardBundlesView`/`DashboardBundleDetailView`
  (`/api/dashboard/bundles/`), same 404-not-403 cross-restaurant scoping and multipart-image-upload
  posture as menu items. `DashboardBundleWriteSerializer`'s `items` field validates every
  `menu_item_id` belongs to the same restaurant (same posture as `OrderCreateSerializer`), and on
  update fully *replaces* the bundle's constituent set rather than diffing — matches how the
  dashboard form always submits the picker's complete current state.
- **Real bug found and fixed during live verification, not theoretical**: creating a bundle via the
  dashboard failed every time with `{"items": ["This field is required."]}`, even though the
  frontend genuinely sent a non-empty `items` array (JSON-stringified into one multipart form field,
  the same workaround this endpoint needs for a nested list to survive multipart encoding alongside
  an optional image upload). The bug: DRF's nested `items` field is a `ListSerializer`, and
  `ListSerializer.get_value()` special-cases *any* dict-like object exposing a `getlist()` method
  (`html.is_html_input()`) by parsing bracket-notation keys (`items[0][menu_item_id]`) instead of
  reading a plain value — and `request.data` for a multipart request is a Django `QueryDict`, which
  keeps `getlist()` even after being copied and mutated. Reassigning the parsed Python list back
  into that same QueryDict (`data["items"] = parsed_list`) was therefore silently ignored; DRF never
  even looked at it. Fixed in `_parse_bundle_items()` by rebuilding a genuine plain `dict` (no
  `getlist`) before handing it to the serializer, sidestepping the special-casing entirely. Caught
  live (not by inspection) — first save attempt in-browser reproduced the exact error, fixed, and
  the retry succeeded with the real bundle correctly created and its constituents echoed back.
- **Public menu endpoint**: `RestaurantMenuSerializer` gains a `bundles` field (available bundles
  only, same `is_available` filter as `menu_items`) so the student app can browse them without a
  second request.
- **Restaurant dashboard UI**: new "Bundles" section in the Manage tab, right after Menu Items (it's
  built from that same list) — `BundleForm` (name, price, an inline item picker with a +/− quantity
  stepper per existing menu item, optional image) + `BundleRow` (availability `Switch`, constituent
  list, edit/remove), same CRUD-section pattern as Menu Items/Happy Hour. `OrderCard` on the Queue
  tab renders a bundle line as a distinct grouped unit — `[Bundle] name` plus an indented
  constituent list — so kitchen staff see exactly what to prepare, not just a price. Localized
  across all 4 dashboard languages (English "Bundle"/"Bundles", German/Turkish "Kombi"/"Kombis" —
  the idiomatic loanword both languages already use for a fast-food combo meal, not a literal
  translation of "bundle" — Arabic "وجبة"/"الوجبات المجمّعة", matching Arabic fast-food usage for a
  combo meal). Key-parity verified across all four locale files after the addition.
- **Student app**: `RestaurantMenuScreen` gets a dedicated "Bundles" section (Label-scale "Bundle"
  tag, name, constituent list, fixed price, one-tap Add with its own quantity stepper — same fast
  interaction as a regular menu item, not a slower picker flow). `CartContext`'s `CartLine` became a
  discriminated union (`MenuItemCartLine | BundleCartLine`) instead of assuming every line is a menu
  item; `cartLineId()`/`menuItemLineId()`/`bundleLineId()` give every line a stable, kind-prefixed
  identity (menu item ids and bundle ids are independent sequences — a bare numeric id could
  collide between the two) used everywhere a line is looked up or updated. Cart/Checkout/Tracking/
  History all render a bundle line as itself — `[Bundle] name` plus its constituents — never
  flattened into separate per-constituent lines with individual prices, per the explicit ask.
  Bundles deliberately don't support per-item notes (out of this feature's scope, matching the
  backend snapshot) — the cart's note-editing UI simply doesn't render for a bundle line.
- **Reorder — a deliberate, flagged scope cutoff, not an oversight**: `useReorder.ts`'s matching is
  keyed on `menu_item_id`, which is `null` for a bundle `OrderItem` row — so a past bundle line is
  automatically treated the same as a since-deleted menu item ("No longer available: X" in the
  reorder preview, skipped rather than added). Extending reorder to also re-resolve and re-add past
  bundles was judged out of scope for this pass (the request asked for correct *display* across
  history, not full reorder-readd support for a second sellable kind) — flagged here for a future
  pass if wanted, not silently decided.
- **Verified live, fully end-to-end, nothing mocked**: created a real bundle ("Chicken Doner + Fries
  Combo", 2× Chicken Doner + 1× Fries, €8.00) from Campus Kebab House's real existing menu items
  through the actual dashboard UI (this is where the multipart/`ListSerializer` bug above was
  caught and fixed live, not found by inspection), confirmed it on the real public menu endpoint,
  added it to a real student cart alongside a plain menu item (Falafel Wrap) and confirmed both
  render correctly with independent quantity steppers and a correct combined subtotal (€13.50) on
  `RestaurantMenuScreen` and `CartScreen`. Confirmed the checkout order summary shows
  `1× [Bundle] Chicken Doner + Fries Combo` with its constituents listed, separate from the plain
  item line. Placed a real order via a genuinely confirmed Stripe test PaymentIntent (not mocked),
  and confirmed the bundle rendered correctly — as itself, with the correct frozen constituents and
  price — across all four remaining surfaces: the restaurant dashboard's Queue tab (kitchen view,
  `[Bundle]` tag + indented constituent list), the student's tracking screen (`OrderStatusScreen`),
  and the order history screen (`OrderHistoryScreen`), including confirming Reorder's graceful
  "No longer available" skip for the bundle line described above. All test data (the order, a
  temporary test student/session, and the verification bundle itself) cleaned up after verification.
  Backend checks (`manage.py check`, `makemigrations --check`) and both frontend builds (`tsc -b` +
  `vite build`) clean throughout.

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