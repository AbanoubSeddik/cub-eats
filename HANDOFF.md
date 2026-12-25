# CUB Eats — Handoff Document

Campus food delivery platform for Constructor University Bremen. This document takes you from
**why the project exists** to **exactly what is built, how it was verified, and what is still open**.
It is a narrative overview; the exhaustive, per-feature engineering log (every bug found, every
judgment call) lives in [`CLAUDE.md`](./CLAUDE.md). Read this first, then `CLAUDE.md` when you need
the detail behind a specific area.

- **State of the code:** last commit at time of writing is `dbfe785` (2026-08-23). 50 commits, built
  between 2026-08-09 and 2026-08-23.
- **Maturity:** feature-complete for a pilot, verified by live end-to-end testing, **not yet
  launched** and **with no automated test suite** (see §9).

---

## 1. The idea

### The problem
At Constructor University Bremen, students order food from 5–6 local restaurants through informal
**WhatsApp groups** (one per restaurant):

1. Student posts order + drop-off location + payment method (cash/card) in the group.
2. A restaurant admin manually replies "ok".
3. A driver phones the student on arrival; the student walks down to collect.

Uber Eats, Wolt and Lieferando don't reliably serve the campus — their economics need citywide
driver density. So the gap is **coverage and reliability, not UX polish**. The WhatsApp workaround
persists because it has zero onboarding, no app install, no card requirement, and a human confirms
every order.

### The vision
A centralized platform that beats the WhatsApp system for **both** students and restaurants, so both
switch voluntarily. Long-term viability threshold: ~300+ orders/day. Revenue modelling is
deliberately deprioritized until the product is validated; only a tiny per-order **service fee**
(€0.50–1, currently €0.75) is in scope.

### The governing constraint
It must stay **faster and clearer than posting in a WhatsApp group**. The design system, pacing
and feature choices all trace back to this (no onboarding carousel, no cinematic transitions, no
hidden gestures, every primary action visibly tappable).

### Why it's tractable
Everything is geographically tiny: 4 colleges, ~a dozen drop points, a handful of restaurants, all
within a few hundred metres. The product is framed around that — "The Short Walk" design concept
(fixed points, short legible routes, status as a route filling in).

---

## 2. Key decisions and scope calls (and their reversals)

Read these before assuming anything about scope — several early decisions were later deliberately
reversed.

| Topic | Decision |
|---|---|
| **Food payment** | **Reversed: students can pay the full order in the app.** Choices: *Pay now in the app* / *Cash on delivery* / *Card on delivery*. Pay now uses **Stripe Connect Express** destination charges (`on_behalf_of` + `transfer_data` to the restaurant, application fee = service fee) — the food money goes straight to the restaurant, which keeps Stripe's automatic payouts; the platform never holds it. Payments are **authorized at checkout and captured when the restaurant accepts**, released otherwise. Service fee (€0.75) is the same for every method (no card surcharge, §270a BGB). See `CLAUDE.md` → "Online payment (Stripe Connect)". |
| **Auth (students)** | Phone number + SMS OTP via **Twilio Verify**. No passwords/accounts. Built behind `apps/students/otp_client.py` so the provider is swappable. |
| **Auth (restaurants/drivers)** | Per-entity **magic-link token**, sent as `Authorization: Bearer`; only its SHA-256 is stored (`dashboard_token_hash`, `token_hash`), so a link is shown once (on creation/regeneration). Links are `/login#t=<token>` (fragment — never reaches a server); legacy `/login/<token>` still works and is rewritten immediately. Restaurants regenerate their own dashboard link and any driver's link from Manage; deactivating/regenerating closes open sockets. No account system. |
| **Auth (WebSockets)** | No credential in any WS URL: clients POST `/api/ws-tickets/…` with their bearer token for a single-use ≤60 s signed ticket, then connect with `?ticket=`. Origins checked (`WS_ALLOWED_ORIGINS`). Order detail + order socket only for the order's student or group members. See `CLAUDE.md` "Security hardening: tokens & realtime". |
| **Hardware** | An ESP32 order-acceptance device (OLED, buttons, thermal printer) was designed, then **paused**. Not in this repo's scope. |
| **Driver app** | Originally deferred → **later fully built** (4 stages). |
| **Admin panel** | Restaurants manage their own data in the dashboard (Manage, History, Analytics, Report tabs). The founder-facing cross-restaurant view is now **built inside Django admin**: the **Founder metrics dashboard** (admin index → "Founder metrics"; staff login + `metrics.view_foundermetrics` permission, no public/DRF endpoint) — orders/day chart, new vs returning students, retention, per-restaurant table + CSV, WhatsApp-link funnel, group orders, slots, money incl. estimated Stripe fees, live health alerts. See `CLAUDE.md` → "Founder metrics dashboard". **Restaurant onboarding is self-service:** the founder creates an invite in admin ("Create restaurant invite" → single-use, expiring `/join#i=…` link, shown once), the restaurant runs a 6-step wizard in the dashboard (profile → menu → slots → drivers → Stripe → done with its login link shown once); the restaurant stays hidden from students until it is open with ≥ 1 available item. See `CLAUDE.md` → "Restaurant self-service onboarding". |
| **PWA vs native** | Started as PWA ("zero install"). Later decided the **student app should be a real downloadable app** via **Capacitor** (needed for proper push + eventually iOS Live Activities). The restaurant dashboard stays web-only. Native push is **on hold** pending the paid Apple Developer account. |
| **Push notifications** | Built real **Web Push (VAPID)** — free, no Apple account — which also fixed a gap: the old "out for delivery" notification only worked while the app was open. |
| **Imagery** | Originally "no AI/stock photos". **Reversed by the founder:** AI-generated and Google-sourced images are allowed. The copyright risk of Google-sourced images was raised and **knowingly accepted**. |
| **Student-app languages** | English only (Constructor is English-instruction). The **restaurant dashboard** is localized EN/DE/TR/AR with real RTL — translations are **machine-drafted and need native-speaker review**. |
| **Rush-hour alert** | Built, then **retired** and replaced by **Happy Hour** (a reframed `Deal`) — the founder's original request was a scheduled discount window, which the first build had misread. |
| **Custom drop-off address** | Initially "fixed colleges only, no free text". **Un-deferred**: students can search an address or drop a pin, geofenced to 15 km of campus, enforced server-side. |
| **Group ordering / shared cart** | **Paused.** A scoped-down design (one payer, shared live cart, items tagged by contributor) is written up in `CLAUDE.md`. |

---

## 3. Architecture

### Stack
- **Backend:** Django 5.2 LTS + Django REST Framework + **Django Channels** (WebSockets, Redis channel
  layer, served by Daphne) + **Postgres** (psycopg 3). Chosen over FastAPI because Channels gives
  WebSockets without a second framework and the ORM/migrations suit the audit-heavy relational model.
- **Frontends:** three separate Vite + React + TypeScript + Tailwind v4 apps.
- **Maps:** Leaflet + OpenStreetMap tiles (no API key). Geocoding via **Photon** (komoot, free public
  instance). Driver navigation is a plain Google Maps deep link (no SDK, no key).
- **Payments:** Stripe (PaymentIntent, service fee only, auto-refunds).
- **Infra:** `docker-compose.yml` runs Postgres 16 + Redis 7 for local dev. No production
  deployment exists yet.

### Repo layout
```
backend/                Django project (config/) + apps: locations, orders, payments, restaurants, students
frontend/student-app/        Student PWA + Capacitor iOS/Android shells        (dev port 5173)
frontend/restaurant-dashboard/ Restaurant web dashboard                       (dev port 5174)
frontend/driver-app/         Driver web app                                    (dev port 5175)
docker-compose.yml      Postgres + Redis
CLAUDE.md               Detailed engineering log + project spec (authoritative for fine detail)
HANDOFF.md              This file
```

### Core data model
`College` → `DropPoint` (lat/lng, nullable block label) · `Restaurant` (dashboard token, open/closed)
· `MenuItem` · `Bundle`/`BundleItem` · `Deal` · `Driver` (token, live position) · `Student` (phone,
name, referral code, credits, notification prefs) · `Order` · `OrderItem` · `OrderStatusEvent` ·
`PushSubscription` · `StudentSession`.

Notable modelling choices:
- **Snapshotting everywhere.** `OrderItem` copies name/price/qty (and a bundle's constituents);
  `Order` freezes the applied deal title/discount and the decline message. Later menu/deal/bundle
  edits or deletions never rewrite history. `menu_item`/`bundle`/`deal` FKs are `SET_NULL`,
  reference-only.
- **`Order.drop_point` XOR custom location** (`custom_lat/lng/address`) — a discriminated choice,
  same pattern as menu-item-vs-bundle on `OrderItem`.
- **No separate `DriverAssignment` model** — a nullable `Order.driver` FK is enough for v1 (no
  multi-driver handoff or assignment history). Revisit if that need appears.

### Order state machine
```
placed ─► confirmed ─► out_for_delivery ─► delivered
placed ─► refused | cancelled (student) | expired (timeout)
```
- One function, `transition_order_status()`, is the **only** place status changes: idempotent,
  row-locked, audit-logged to `OrderStatusEvent`.
- Refund-eligible terminal states (`refused`/`cancelled`/`expired`) commit the transition
  **first**, then attempt the Stripe refund after commit — a Stripe outage can never block or undo
  the transition. Failures set `refund_status=failed`, are logged at ERROR and filterable in admin.
- Realtime + push side-effects are deferred to `transaction.on_commit`.

### Realtime
WebSocket consumers: restaurant dashboard (`order.new`, status/assignment changes, driver
locations), per-order student channel (status + live driver position), driver channel (new
dispatches), group cart. Auth by single-use ticket (`?ticket=`, from `POST /api/ws-tickets/…`),
fetched fresh on every (re)connect; `OriginValidator` in front; consumers re-check their principal
periodically and on revocation (close 4401 = link no longer valid, 4004 = no longer allowed).

### Notable cross-cutting rules
- **Server re-verifies everything the client "pre-checks"** — Stripe amount/status/currency,
  the 15 km geofence, bundle availability windows, cross-restaurant scoping (404-not-403).
- **Restaurant-scoped endpoints** all filter on `request.user` and return 404 for other
  restaurants' objects.
- Phone numbers are exposed only on dashboard/driver serializers, never on the public order
  endpoint.

---

## 4. Build history

| Dates (2026) | Phase | What landed |
|---|---|---|
| Aug 9 | **Foundation** | Django/Channels project, all core models, state machine, WebSocket channel, token auth, order placement, Stripe service-fee checkout, student PWA (location picker, menu, cart, checkout), Twilio OTP, restaurant dashboard, real Leaflet map. |
| Aug 10–12 | **Design system + polish** | "The Short Walk" design system (Inter, tokens, primitives), retrofitted onto every screen (Slices A–F): route-fill tracking, add-to-cart hop, restaurant identity system, checkout restructured into 3 steps, order-confirmed screen. Dashboard ported to the same system. Bug-fix pass (cart race, WS reconnect, security-relevant malformed-token crash). |
| Aug 16–18 | **Pre-pilot hardening** | Order history/reorder, student phone on dashboard, **auto-refund on refusal**, **dark mode**, **Capacitor Stage 1** (iOS verified, safe-area fixed), restaurant open/closed, real image uploads, swipe gestures, photo-led visuals, **cancellation + auto-expiry**, per-item notes, abuse guardrails (rate limits), "order my usual", **referral mechanic**. |
| Aug 19 | **Push, Deals, Driver flow** | Web Push infra, notification Settings, dashboard **Manage tab** (menu CRUD), **Deals/Offers**, Driver flow stages 1–3 (backend, dashboard drag-and-drop dispatch UI, driver app). |
| Aug 20 | **Driver GPS + i18n** | Driver flow stage 4 (live GPS on student map + dashboard map), restaurant-dashboard EN/DE/TR/AR with RTL, ETA + route line, Rush-hour alert → **Happy Hour**, **Bundle meals**. |
| Aug 21 | **Custom location + driver nav** | Custom student location (Photon search + pin-drop + 15 km server-side geofence), driver "Open in Google Maps" button. |
| Aug 23 | **First external testing + follow-ons** | Fixed two bugs found by friend testing; student **name** at signup; **time-limited bundles**; restaurant **Order History** tab; restaurant **Analytics** tab (most-ordered items). |

---

## 5. What exists today, by surface

### Student app (`frontend/student-app`)
Flow: **Login (OTP) → Restaurant → Drop-off → Checkout**.
- Phone OTP login, name collection at first login, referral code at signup.
- Restaurant list + menu (items, bundles incl. time-windowed, active Happy Hour banner), cart with
  per-item notes, swipe-to-add/remove.
- Location: map + list of colleges/blocks **or** a custom address (Photon type-ahead search, or
  tap/drag a pin with reverse-geocoded label), ≤ 15 km from campus.
- Checkout: confirm drop-off → payment method (cash/card, informational) → Stripe Payment Element
  for the service fee (skipped when a referral credit covers it).
- Order confirmation screen → live tracking: 4-waypoint route-fill, `out_for_delivery` takeover
  banner, live driver map with ETA + route line, cancel (while `placed`), clear refused/expired
  copy including the restaurant's actual decline message and refund outcome.
- History + reorder (+ "order my usual"), Profile (name, referral code, credits), Settings (dark
  mode, per-category notification preferences), dark mode, installable PWA, real server-sent
  Web Push, Capacitor iOS/Android shells.

### Restaurant dashboard (`frontend/restaurant-dashboard`)
Magic-link login. Four tabs:
- **Queue** — live order cards (accept / refuse-with-reason / dispatch); 3-region layout: new
  orders, accepted-awaiting-driver, one drop zone per driver (native HTML5 drag-and-drop to assign,
  per-driver batch "Out for Delivery"); live drivers map.
- **Manage** — open/closed toggle, Happy Hour (deals), driver roster (regenerate & share a driver's link; links shown once), dashboard link regeneration, menu-item CRUD
  with image upload, bundle CRUD with optional one-time availability window.
- **Analytics** — most-ordered items over the last 30 days (stock-planning oriented; bundles are
  expanded into their constituent items; unfulfilled orders excluded).
- **History** — every terminal-state order with search (order #, student, phone, driver) and
  status filter, tap-to-expand detail.
- EN/DE/TR/AR with RTL.

### Driver app (`frontend/driver-app`)
Magic-link login; one screen. Active orders grouped and colour-coded by college, sorted by block,
large block letter, icon-only tap-to-call, **Open in Google Maps** deep link, **Delivered** action.
Foreground-only GPS sharing (every 5 s, only while holding an active dispatched order) with a
real-context permission prompt.

### Backend highlights
Order placement (Stripe verified server-side, replay-protected), state machine + audit log, refund
pipeline, WS fan-out, rate limiting (OTP 3/h per *normalized* phone + 10/h per IP + global daily SMS cap, verify-otp 10/h per phone/IP, orders 10/h per student), expiring hashed student sessions + logout, Web Push sender (push-service host allowlist),
auto-expiry sweep, Django admin for all models (with refund-status and cancel/refuse-count columns
for manual fraud visibility).

---

## 6. Running it locally

**Prerequisites:** Docker, Python 3.12+ (project was developed on 3.14), Node 20+.

```bash
# 1. Infra
cp .env.example .env            # then fill in real keys (see §7)
docker compose up -d            # Postgres + Redis

# 2. Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements.lock   # fully pinned + hashed (preferred)
# requirements.txt is the human-edited source (bounded ranges). After editing it, regenerate
# the lock in a throwaway venv and commit both:
#   pip install pip-tools && pip-compile --generate-hashes --allow-unsafe --strip-extras \
#     --no-emit-index-url -o requirements.lock requirements.txt
python manage.py migrate
python manage.py seed_locations          # the 4 colleges + real drop-point coordinates/colours
python manage.py seed_dev_restaurants    # extra dev restaurants (combine with your own via admin)
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000  # Daphne serves HTTP + WebSocket

# 3. Frontends (each in its own terminal)
cd frontend/student-app          && npm install && npm run dev   # :5173
cd frontend/restaurant-dashboard && npm install && npm run dev   # :5174
cd frontend/driver-app           && npm install && npm run dev   # :5175
```
Each frontend has a `.env.example` (`VITE_API_BASE_URL`, `VITE_WS_BASE_URL`).

**Onboarding a new restaurant (local testing):** admin → Restaurant invites → Add ("Create
restaurant invite") → open the link shown once (`http://localhost:5174/join#i=…`) and run the wizard.
The new restaurant only appears in the student app once it is open with ≥ 1 available menu item.

**Getting magic links for the dashboard/driver apps (local testing):** tokens are stored hashed,
so an existing link can't be read back — issue a fresh one (this invalidates the previous link):
```bash
python manage.py issue_login_link --restaurant <id or slug>   # → http://localhost:5174/login#t=<token>
python manage.py issue_login_link --driver <id>               # → http://localhost:5175/login#t=<token>
```
Or in Django admin: creating a restaurant/driver, or the "Regenerate … link" action, shows the new
link once as a message. Once logged into the dashboard, Manage → **Dashboard link** regenerates the
restaurant's own link and the driver roster's **Regenerate & share link** issues driver links
(adding a driver shows its link once). Open the link as-is; the app strips the `#t=…` from the
address bar. Old-style `http://localhost:5174/login/<token>` links still work.
`DASHBOARD_APP_BASE_URL` / `DRIVER_APP_BASE_URL` set the host in generated links. If you serve the
frontends from other origins (other ports, tunnels), add them to `CORS_ALLOWED_ORIGINS` — WebSocket
origins default to the same list (`WS_ALLOWED_ORIGINS`), otherwise sockets are refused (403).

**Quality checks used throughout:** `python manage.py check`,
`python manage.py makemigrations --check --dry-run`, and `npm run build` (`tsc -b && vite build`)
in each frontend.

**Pre-release security gate:** `scripts/security-audit.sh` (needs `pip install pip-audit`, or set
`PIP_AUDIT=...`) runs `pip-audit` on `backend/requirements.lock`, `npm audit --omit=dev
--audit-level=high` in all three frontends (both gating — non-zero exit on any finding), and
`manage.py check --deploy` (report-only; a dev `.env` always warns). Run it before every release
and after any dependency change. Accepted exceptions live in the script's `PIP_AUDIT_IGNORES`, each
with a justification (currently only Pillow GHSA-rr9w-vmjp-9cg9, no fix released, ImageMath unused).
Known residual: 4 moderate npm findings in student-app (`glob`/`minimatch` via
`vite-plugin-pwa → workbox-build`, build-time only; npm's only "fix" is a downgrade of
vite-plugin-pwa to 1.1.0).

**Important:** `runserver` also starts the background sweep thread (escalation SMS, order expiry,
idle-group expiry, abandoned-authorization release). If Daphne is ever run directly instead, none
of those run — schedule the management commands instead (cron table in §9, "Production checklist").

**Settings are fail-closed (security hardening):** `DJANGO_DEBUG` defaults to **False** and there is
**no default `DJANGO_SECRET_KEY`** — `.env.example` carries explicit dev-only values for both, so a
fresh `cp .env.example .env` keeps working. With `DJANGO_DEBUG=False`, a system check refuses to
start the process while the config still looks like dev (weak key, placeholders, localhost CORS,
default admin path — see §9). Admin is at `DJANGO_ADMIN_URL` (default `admin/` locally); 5 failed
admin logins for one username from one IP lock that pair out for an hour (`python manage.py
axes_reset` to clear). Test suite: `python manage.py test` (364 tests incl. a route walk that fails if
any endpoint is reachable unauthenticated without being on its public allowlist —
`apps/core/tests/test_route_walk.py`).

### Testing on real phones / with friends (tunnels)
Cloudflare quick tunnels worked well (`brew install cloudflared`,
`cloudflared tunnel --url http://localhost:<port>`). You need **four** tunnels (backend + three
apps) and, for each run: add the three frontend origins to `CORS_ALLOWED_ORIGINS` and the backend
hostname to `DJANGO_ALLOWED_HOSTS` in `.env`; point each frontend's `VITE_API_BASE_URL` /
`VITE_WS_BASE_URL` at the backend tunnel (`https://…` / `wss://…`); add
`server.allowedHosts: ['.trycloudflare.com']` to each app's `vite.config.ts` (Vite blocks unknown
hosts by default); restart everything. Hostnames are random per run. (Those `allowedHosts` edits
were kept out of the committed code — they exist only as uncommitted local changes.)

---

## 7. Configuration and external accounts

Keys in `.env.example`: Postgres/Redis, `DJANGO_*`, `STRIPE_*`, `TWILIO_*`, `VAPID_*`, order-expiry
timings, `ANALYTICS_TOP_ITEMS_WINDOW_DAYS`, the custom-location settings (`CAMPUS_CENTER_LAT/LNG`,
`MAX_CUSTOM_LOCATION_DISTANCE_KM`), and the security/privacy block: `DJANGO_ADMIN_URL`,
`TRUSTED_PROXY_COUNT`, `DJANGO_SECURE_*` (proxy SSL header, SSL redirect, HSTS ramp),
`DJANGO_CSRF_TRUSTED_ORIGINS`, `DRF_THROTTLE_*_RATE`, `AXES_*`, `MAX_IMAGE_UPLOAD_BYTES`,
`DASHBOARD_PHONE_VISIBLE_DAYS`, `PERSONAL_DATA_RETENTION_MONTHS`, `STUDENT_SESSION_MAX_AGE_DAYS`
(production values: §9 checklist). `.env` is gitignored and was **never committed**

timings, `ANALYTICS_TOP_ITEMS_WINDOW_DAYS`, `ANTHROPIC_API_KEY` + `MENU_IMPORT_*` (menu import), and the custom-location settings (`CAMPUS_CENTER_LAT/LNG`,
`MAX_CUSTOM_LOCATION_DISTANCE_KM`). `.env` is gitignored and was **never committed**
(verified against full git history before publishing).

| Service | Status |
|---|---|
| **Stripe** | Service-fee flow worked in test mode before; the new **Connect** flow (authorize → capture on accept, Express onboarding, webhooks) is covered by 64 mocked tests and was live-verified with only the Stripe SDK stubbed — **not yet run against real Stripe**. Needs Connect enabled on the platform account, `STRIPE_WEBHOOK_SECRET` (+ `STRIPE_CONNECT_WEBHOOK_SECRET` in production), `DASHBOARD_APP_BASE_URL`. A verified German business account is required before real money. Manual test plan below. |
| **Twilio Verify** | Integration is real and was verified against the live API, **but sending SMS requires paid account credit** — real OTP delivery has not been exercised. Until topped up, OTP-gated flows were tested by creating student sessions directly or by stubbing only the two Twilio-dependent calls. |
| **VAPID (Web Push)** | Keys are generated locally (regenerate command in `.env.example`). Real browser-to-device delivery was not observable in the dev sandbox; the send pipeline was verified against the real FCM endpoint. |
| **Photon / OSM tiles** | Free public services, fine at pilot scale. Both are one-line swaps to a dedicated/self-hosted provider if usage grows. |
| **Anthropic API (Claude — menu import)** | `ANTHROPIC_API_KEY` (server-side secret, `.env` only; placeholder = the "Import menu from photo/PDF" feature is hidden). Never called for real yet — all 45 tests mock the client and the UI was live-verified with only the SDK client stubbed. Before onboarding restaurants: create a key at platform.claude.com, set a monthly spend limit there, run `python manage.py try_menu_import <photo/pdf>` on a real menu. ≈ $0.15–0.25 per typical import (Opus 5.5), capped at `MENU_IMPORT_DAILY_LIMIT` (10) per restaurant/day. Uploaded menu images are sent to Anthropic (not stored by us) — mention in the privacy policy. See `CLAUDE.md` → "Menu import from photo/PDF". |
| **Apple Developer ($99/yr) / Google Play ($25)** | Not purchased. Needed for store distribution, native push and Live Activities. |

**Stripe Connect manual test plan (test mode, Connect enabled):**
1. `.env`: real `sk_test_…`/`pk_test_…`; `DASHBOARD_APP_BASE_URL`/`STUDENT_APP_BASE_URL` = your local
   dashboard/student origins. Run the backend on `127.0.0.1:8000`.
2. `stripe login`, then `stripe listen --forward-to http://127.0.0.1:8000/api/payments/webhook/ --forward-connect-to http://127.0.0.1:8000/api/payments/webhook/`;
   put the printed `whsec_…` in `STRIPE_WEBHOOK_SECRET`, restart the backend.
3. Dashboard → Manage → Online payments → **Set up online payments** → complete Express test
   onboarding (test data, `000000000` routing etc. as Stripe suggests) → back on Manage the card says
   Payments/Payouts enabled (also check the `account.updated` webhook line in `stripe listen`).
   **Open Stripe dashboard** opens the Express dashboard.
4. Student: cart → checkout → **Pay now** → card `4242 4242 4242 4242` → order placed. In the Stripe
   dashboard the PaymentIntent is *Uncaptured*, amount = food + €0.75, application fee €0.75, on
   behalf of the restaurant account.
5. Dashboard **Accept** → intent *Succeeded*; connected account balance shows the food net; card
   shows PAID; driver app shows "PAID — don't collect money".
6. New Pay-now order → **Refuse** (and one **Cancel** by the student, one left to **expire**) →
   intent *Canceled*, no charge/fee; tracking says "No money was taken".
7. Cash order → fee intent uncaptured until Accept, captured after; refuse another → released.
8. Card `4000 0000 0000 9995` (insufficient funds) → declined at checkout, no order. Capture failure:
   place an order, cancel the intent in the Stripe dashboard, then Accept → card turns red
   "collect at the door" (admin filter `payment_status = capture_failed`).
9. Admin → Orders → a delivered Pay-now order → action **Refund captured payment** → refund with the
   transfer reversed and application fee refunded.
10. `stripe trigger payment_intent.succeeded` etc. are acknowledged; a request with a wrong signature
    → 400.
11. Security hardening checks (see `CLAUDE.md` → "Security hardening: payments & order input"):
    the 11th intent within an hour for one student → 429 and a friendly checkout message; a PaymentIntent
    in the Stripe dashboard carries `cubeats_student_id`/`cubeats_restaurant_id`/`cubeats_kind`
    (+ `cubeats_cart` for Pay now) metadata; capture failure (step 8) followed by a late
    `payment_intent.succeeded` → order shows `capture_review` (dashboard: "went through late — still
    collect at the door"), refund it from admin.

**Stripe console steps before launch (security):**
- **Radar rules** (Dashboard → Radar → Rules; Radar for Fraud Teams for custom rules): keep the
  default "block if CVC/postal check fails"; add `Block if :card_count_for_ip_address_daily: > 3`,
  `Block if :declined_charges_per_ip_address_hourly: >= 3`,
  `Review if :card_count_for_customer_email_daily: > 2` (or the metadata-based equivalent
  `::cubeats_student_id::`), and `Block if :risk_level: = 'highest'`; enable 3-D Secure "request
  when required". Turn on Radar's card-testing protection (on by default for most accounts).
- Webhook endpoints: platform endpoint (events `payment_intent.succeeded`, `payment_intent.canceled`)
  and a **Connect** endpoint (`account.updated`) → set `STRIPE_WEBHOOK_SECRET` /
  `STRIPE_CONNECT_WEBHOOK_SECRET`. Subscribe only to those events.
- Use a **restricted API key** for the backend (PaymentIntents write, Refunds write, Connect
  Accounts/Account Links/Login Links write, everything else none) instead of the full secret key.
- Behind a reverse proxy, set `REST_FRAMEWORK["NUM_PROXIES"]` so the per-IP intent throttle keys on
  the real client IP (it deliberately ignores `X-Forwarded-For` otherwise).
- Admin: the "Refund captured payment" action is superuser-only; "Retry capture" needs change
  permission on orders. Filter `payment_status = capture_review` daily until volumes justify alerts.

⚠️ `.env.example`'s `DJANGO_SECRET_KEY`/`DJANGO_DEBUG=True` are **dev-only**. There is no longer a
code default for either; a `DJANGO_DEBUG=False` process with the example key (or any other dev
leftover) refuses to start — see §9's production checklist.

---

## 8. How it was verified

Every feature was verified **live against the real running stack** (real Postgres/Redis/Stripe test
API/WebSockets), not just unit-level. Typical pattern: drive state through the real services
(`place_order()`, `transition_order_status()`, etc.) or the real HTTP API, then confirm in the real
browser UI via DOM/network inspection. Hand-computed expectations were used where numbers mattered
(e.g. the analytics totals). Several real bugs were caught this way and are recorded in `CLAUDE.md`
(DRF multipart checkbox default, ListSerializer/QueryDict quirk, a StrictMode effect wedge in
checkout, a precision ceiling that rejected orders *after* a successful charge, and others).

**Known limits of that verification:**
- Stripe's PCI-isolated iframe blocks automation, so the actual `stripe.confirmPayment()` click was
  never automated — **do a manual test-card click-through** (`4242 4242 4242 4242`) on the current
  checkout.
- Real SMS OTP delivery and real device push delivery were not observable (see §7).
- **Android** was scaffolded but never built (no Android SDK on the dev machine). iOS was built and
  run in the simulator.
- The Browser-pane tooling used for UI checks has quirks (coordinate scaling, hung scrolls); those
  were tooling issues, not app bugs.

---

## 9. Known gaps, risks and open items

### Must-do before a real launch
1. **Test suite exists now** (`python manage.py test`, 364 tests) — keep it green; the route walk
   (`apps/core/tests/test_route_walk.py`) must be updated consciously for every new public endpoint.
2. **GDPR privacy policy** — real phone numbers + payments from EU students; needed before pilot.
   `PRIVACY_NOTES.md` lists processors, data flows and retention as input (not legal advice).
3. **Top up Twilio**, verify a real OTP end-to-end; do the manual Stripe click-through.
4. **Production deployment** — none exists yet. Follow the **Production checklist** below.
5. **Stripe business verification** (German legal entity) before real payouts/charges.
6. **Orphaned charges (historical):** the new authorize-then-capture flow closes this class of bug
   (unused authorizations are released and swept). Before the custom-location payment fix, a charge could succeed while order
   creation failed, leaving a PaymentIntent with no `Order` (so the auto-refund never ran). Check the
   Stripe dashboard for succeeded PaymentIntents with no matching `Order.stripe_payment_reference`
   from the friend-testing session and refund manually. (Test mode, so no real money — but the same
   bug class in production would need this recovery.)
7. **Native-speaker review** of the DE/TR/AR translations before restaurant staff see them.
8. **Image rights:** Google-sourced imagery was knowingly approved; revisit before scale.

### Security hardening: student auth/SMS/push — founder actions
Code side is done (see `CLAUDE.md` "Security hardening: student auth/SMS/push"): E.164
normalization + DE-only allowlist for OTP and `alert_phone`, per-phone/per-IP/global-daily OTP
limits, verify-otp throttle, generic Twilio errors, hashed + expiring student sessions with real
logout, push-endpoint allowlist, Android `allowBackup=false`, Happy Hour announcement limit.
**Do these in the Twilio console before topping up credit** — code limits are only one layer:
1. **Verify → Services → (CUB Eats) → Fraud Guard:** enable (Standard or higher). Blocks SMS
   pumping patterns on Twilio's side, free.
2. **Verify service → Geo permissions** (and **Messaging → Settings → Geo permissions** for the
   escalation SMS sender): allow **Germany only**, disable every other country. Must match
   `OTP_ALLOWED_COUNTRY_CODES` / `ALERT_PHONE_ALLOWED_COUNTRY_CODES` if those are ever widened.
3. **Verify service → Rate limits:** optionally add a per-phone-number rate limit as a backstop.
4. **Billing → Usage triggers / alerts:** add a daily and a monthly spend alert (e.g. €5/day,
   €30/month) emailing the founder; consider disabling **auto-recharge** during the pilot so a
   leak is capped at the current balance.
5. Behind a reverse proxy/load balancer in production, set **`TRUSTED_PROXY_COUNT`** to its depth,
   otherwise all students share one per-IP OTP bucket.
6. After deploy, run `python manage.py report_duplicate_students` and merge any reported
   duplicates by hand (report only — it never merges).

### Production checklist (do all of this before the first real user)

**Environment** (the `cubeats.E0xx` system check enforces the starred items whenever
`DJANGO_DEBUG=False` — the process won't start until they're right; `python manage.py check --deploy`
shows the full list from a dev machine):
- ★ `DJANGO_DEBUG=False`; ★ `DJANGO_SECRET_KEY` = `python -c "import secrets; print(secrets.token_urlsafe(64))"`,
  stored in the host's secret store, never in git.
- ★ `DJANGO_ALLOWED_HOSTS` = the API hostname only (no `*`).
- ★ `CORS_ALLOWED_ORIGINS` = the deployed `https://` student/dashboard/driver origins +
  `capacitor://localhost,https://localhost` (native student app). No `http://`/localhost dev origins.
- ★ `STUDENT_APP_BASE_URL`, `DASHBOARD_APP_BASE_URL` = real `https://` origins.
- ★ Real Stripe/Twilio/VAPID values (no placeholders). `sk_test_` only warns (W006) — fine for a
  closed test-mode pilot.
- ★ `DJANGO_ADMIN_URL` = a non-guessable path, e.g. `ops-<random>/`.
- Behind a TLS-terminating proxy: `DJANGO_SECURE_PROXY_SSL_HEADER=True` (only if the proxy
  overwrites `X-Forwarded-Proto`) and `TRUSTED_PROXY_COUNT=1` (else rate limits and admin
  lockouts all key on the proxy's IP; W012 warns).
- HSTS: starts at `DJANGO_SECURE_HSTS_SECONDS=3600`. After a week of clean HTTPS raise to 86400, then
  604800, then 31536000; only then, if every subdomain is HTTPS, `..._INCLUDE_SUBDOMAINS=True`
  and finally `..._PRELOAD=True` + hstspreload.org submission (hard to undo). Until then
  `check --deploy` reports exactly two accepted warnings: security.W005 and W021.
- `DJANGO_CSRF_TRUSTED_ORIGINS` only if the admin is served from another origin.

**Process layout**
- ASGI server: `daphne -b 127.0.0.1 -p 8000 config.asgi:application` (or bound to the private
  container network) behind nginx/Caddy/a managed LB doing TLS. Never publish Daphne/Postgres/Redis
  ports publicly.
- Proxy: cap request bodies (`client_max_body_size 8m;` in nginx — uploads are validated at 5 MB
  in Django, this stops bigger bodies earlier), pass `X-Forwarded-For`/`X-Forwarded-Proto`, forward
  WebSocket upgrades for `/ws/`.
- `python manage.py migrate` on deploy (`restaurants/0016` refuses to run if any menu item/bundle
  has a price ≤ 0 or a deal an invalid discount — it lists the rows; fix them in admin first).
- `python manage.py collectstatic` and serve `STATIC_ROOT` from the proxy/CDN (admin CSS).
- **Scheduled jobs** — the in-process sweep thread only runs under `runserver`. With Daphne, run
  these from cron / a systemd timer / a k8s CronJob (all idempotent, safe to overlap):
  ```
  * * * * *  python manage.py escalate_unaccepted_orders     # missed-order SMS (needs <= 1 min cadence)
  * * * * *  python manage.py expire_stale_orders            # placed > ORDER_EXPIRY_MINUTES -> expired
  */5 * * * * python manage.py expire_idle_groups            # idle group carts
  */5 * * * * python manage.py release_abandoned_authorizations  # card holds that never became orders
  17 3 * * *  python manage.py purge_old_personal_data       # retention (see PRIVACY_NOTES.md)
  ```
  (cron's 1-minute floor makes expiry/escalation up to ~60 s later than the thread's 30 s; if that
  matters, run one small worker process that loops `run_sweeps_once()` instead.) Alert on non-zero
  exits.

**Media serving** (restaurant/menu photos): don't serve `MEDIA_ROOT` through Django (it only does so
under DEBUG). Use object storage (S3-compatible bucket via `django-storages`, or the proxy serving
the directory) on a **separate cookie-less hostname** (e.g. `media.eats.example`), with
`X-Content-Type-Options: nosniff`, the stored `Content-Type` (`image/jpeg|png|webp` — uploads are
re-encoded server-side so the content always matches), and `Content-Disposition: inline` for images
(`attachment` for anything else). Bucket stays private with public read only on that prefix, or
signed URLs — never a world-writable bucket. Back the directory/bucket up.

**Admin access** — the admin is the most powerful surface (refunds, tokens, all PII):
- Restrict it at the proxy to known IPs/VPN (e.g. nginx `location /ops-xxxx/ { allow <ip>; deny all; }`),
  or put it behind an access proxy (Cloudflare Access / Tailscale) — strongly recommended.
- Strong unique superuser password; only the founder gets `is_superuser`.
- 2FA: not built in (decision: `django-otp` needs device enrollment + an admin-site swap, and
  getting it wrong locks the only admin out — IP allowlisting/an access proxy gives more for less
  at pilot scale). If the admin must be internet-reachable, add `django-otp` + TOTP first.
- django-axes lockout is on (5 failures per username+IP → 1 h, `manage.py axes_reset_username <u>`).

**After deploy, verify**: `curl -I https://api…/api/health/` → 200; `curl -I http://api…/api/colleges/`
→ 301 to https; response has `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`; `/admin/` → 404; an anonymous `GET /api/dashboard/queue/` → 401/403; a 404
page shows no URL list.

### Support & disputes (ratings + problem reports)
Students rate delivered orders (👍/👎 + tags) and report problems ("Problem with my order", 48 h
after delivery; "never arrived" after 45 min out for delivery) with an optional photo. The founder
resolves them in **Django admin → Ratings & problem reports** (detail → *Resolve this report*):
refund (superuser only, Stripe, pay-now/captured orders only, bounded by what's refundable,
partial allowed), service-fee credit, "resolved by the restaurant" (cash/card orders), no action, or
reject. Nothing is refunded automatically. Routine:
1. Daily: filter **status = open**, sort by age; check **Reporter = flagged** (≥3 reports / 90 days)
   before refunding.
2. A failed refund leaves the report open with the Stripe reason in "Problem refunds" — retry or
   pick another resolution.
3. Prefer resolving in-app over chargebacks: a chargeback on a pay-now order also costs the dispute
   fee. Respond to any Stripe dispute with the report + photo from admin.
4. Photos live in `backend/private_media/` (not public, not in git) — include it in backups and in
   the data-retention/GDPR notes.
5. Not built: restaurant-side notification/reply for reports, founder alerts for old open reports.

### Deliberate gaps / flagged decisions
- ~~A referral credit is not restored if the order it covered is later cancelled~~ — **closed**: a
  consumed credit is restored when its order ends refused/cancelled/expired, and the referral reward
  is now granted on the referee's first **delivered** order (not first placed — that was farmable).
- **Reorder skips bundle lines** rather than reconstructing them.
- Order histories (student + dashboard) are **paginated** (20/page, "Show older orders"); the
  analytics/report endpoints are bounded by their time window and stay unpaginated.
- Restaurant History masks a student's phone on orders older than `DASHBOARD_PHONE_VISIBLE_DAYS`
  (7) and stops matching phone searches beyond that; names stay visible. Admin is unaffected.
- Image uploads via **Django admin** are size/format-validated but **not re-encoded** (EXIF is only
  stripped on the dashboard API path) — founder-only path; re-upload through the dashboard if a
  photo might carry GPS.
- Only **one active Deal per restaurant** at a time (overlaps rejected at creation).
- Bundle windows are a **one-time manual window**, not recurring.
- Driver GPS is **foreground-only** (a locked/backgrounded browser stops sharing); the Capacitor wrap
  of the driver app is the possible later upgrade. ETA is straight-line Haversine at an assumed
  12 km/h, not routed — this applies to the live driver ETA **and** to the pre-dispatch arrival
  estimate (`ready_at` + travel from the restaurant's pickup point, `apps/orders/eta.py`).
- **Prep time & estimated arrival** (see `CLAUDE.md`): accepting = tapping a prep time
  (10/15/20/30/45/60 min), stored as `Order.ready_at`; students see "Ready around 19:40 · arriving
  ~19:55" (slot orders: "Scheduled for …"). **Set `Restaurant.pickup_lat/lng` in Django admin for
  every restaurant** — without it travel is a flat `ETA_DEFAULT_TRAVEL_MINUTES` (10). The estimate
  ignores kitchen batching and driver round trips (several orders on one trip all get the same
  "ready + travel"), so treat it as a best case; the founder dashboard's "Ready-time accuracy"
  section shows how late food actually leaves versus the promised ready time.
- Restaurant onboarding and the founder metrics dashboard are **Django-admin-only** (by design — reuses admin staff auth). Stripe fees on that page are an **estimate** (1.5 % + €0.25 per captured charge); the real figure is on the Stripe dashboard.

  12 km/h, not routed.
- The founder metrics dashboard and restaurant **invites** live in Django admin (by design — reuses admin staff auth); the restaurant then onboards itself through the dashboard's `/join` wizard (`CLAUDE.md` → "Restaurant self-service onboarding"). Invites are copied and sent by hand (no e-mail/SMS sending). Stripe fees on the metrics page are an **estimate** (1.5 % + €0.25 per captured charge); the real figure is on the Stripe dashboard.
- The legacy `image_url` text fields on `Restaurant`/`MenuItem`/`Bundle` still exist alongside the
  real `ImageField`s (kept for backward compatibility; the upload wins when both are set).
- A few stale docstrings in `RestaurantAvatar.tsx` / `lib/identity.ts` still reference the old
  "no AI/stock photos" policy.
- The repo's `CLAUDE.md` was hand-trimmed at one point; it is a good log but not guaranteed to
  contain every historical detail.

---

## 10. Paused / future roadmap

- **Capacitor native push (Stage 2):** blocked on the paid Apple Developer account (free
  "personal team" accounts cannot use Push Notifications at all).
- **iOS Live Activities + Home Screen widget (Stage 3): built** — local updates work in the
  simulator today; remote push-to-update is built but off (needs the paid account + `httpx[http2]`).
  See "iOS Live Activity & widget — founder checklist" below and `CLAUDE.md`.
- **Group ordering / shared cart** (scoped design in `CLAUDE.md`).
- Contact/support channel. (Ratings + "Problem with my order": **built** — see §9 "Support & disputes" and `CLAUDE.md` → "Ratings & problem reports".) (Founder metrics view: **built** — see `CLAUDE.md` → "Founder metrics dashboard".)
- **Custom location Stage 2:** richer downstream display. Custom pins work end-to-end today, but the
  dashboard card just shows the address and the driver app puts them in a synthetic "Custom
  locations" group (no per-pin colour/sorting like the fixed colleges get).
- **ESP32 hardware device** track (separate, paused).
- More restaurant analytics views once the first one proves useful.

---

## 11. Conventions worth knowing before you change things

- **Colour rules** (full detail in `CLAUDE.md`): Navy `#00204D` is the base; **Mobility Blue
  `#00B2FF`** only for the single primary CTA per screen and things genuinely *in motion*; **Healthy
  Green** only for confirmed/out_for_delivery/delivered; **Diversity Red** only for refused +
  destructive; **Shiny Yellow** for placed/pending; college colours stay confined to the
  location/map context. Deviations (e.g. the green call button) are flagged inline as deliberate.
- **Design system** primitives live in each frontend's `components/ui/`; tokens are CSS variables so
  dark mode re-themes without per-component edits.
- **Patterns to reuse:** the audit-snapshot pattern for anything historical; discriminated
  "exactly one of A or B" fields; commit-then-side-effect for anything touching Stripe/push/WS;
  `scheduleStatus`/`toDatetimeLocal` (`restaurant-dashboard/src/lib/schedule.ts`) for any
  starts/ends window UI.
- **Migrations:** keep `makemigrations --check` clean (latest: `restaurants/0018_restaurant_description`, `onboarding/0001_initial`).
- **Comments are intentionally verbose** — the code carries its own rationale for non-obvious
  choices. Read the comment before "simplifying" something.

---

## 12. Where to look first

| If you need… | Start at |
|---|---|
| The full feature-by-feature log and every flagged decision | `CLAUDE.md` |
| Order lifecycle + refunds | `backend/apps/orders/services.py` |
| Order placement validation (geofence, bundles, items) | `backend/apps/orders/serializers.py` |
| All order/dashboard/driver endpoints | `backend/apps/orders/views.py`, `urls.py` |
| WebSocket fan-out | `backend/apps/orders/realtime.py`, `consumers.py` |
| Restaurant models (Deal, Bundle, Driver…) | `backend/apps/restaurants/models.py` |
| Student auth + push | `backend/apps/students/` |
| Stripe wrapper | `backend/apps/payments/stripe_client.py` |
| Student cart/location/checkout state | `frontend/student-app/src/context/` |
| Tracking screen | `frontend/student-app/src/screens/OrderStatusScreen.tsx` |
| Dashboard queue + driver zones | `frontend/restaurant-dashboard/src/screens/QueueScreen.tsx` |
| Prep time / ready time / arrival estimate | `backend/apps/orders/eta.py`, `services.adjust_ready_time` |
| Driver app | `frontend/driver-app/src/` |

## CI (GitHub Actions)

`.github/workflows/ci.yml` runs on every push and pull request:
- **Backend:** `check --fail-level WARNING`, `makemigrations --check`, the full test suite on real
  Postgres 16 + Redis 7 service containers, and `pip-audit` on the hash-pinned lock.
- **Frontends:** for each of the 3 apps, `npm ci --ignore-scripts`, lint, type-check + build, and
  `npm audit --omit=dev --audit-level=high`.

Actions are pinned to commit SHAs, the token is read-only, no repository secrets are used (a
throwaway `DJANGO_SECRET_KEY` is generated per run), and the service ports are published on the
runner's loopback only. Tests run serially: the migration and WebSocket tests aren't safe under
`--parallel`. Keep the pip-audit ignore list in sync with `scripts/security-audit.sh`. Protect
`main` on GitHub (Settings → Branches) to require the CI checks before merging.

## Production deployment (Hetzner)

Everything is in `deploy/`. Follow `deploy/README.md`: buy the server and domain, run `server-setup.sh`, then `init-secrets.sh`, then `deploy.sh`, then add the backup cron.
- **Stack:** one server running Docker Compose. Caddy handles automatic HTTPS and serves the 3 built frontends. Daphne, the sweeper, Postgres and Redis run on the private network with no published ports.
- **Background jobs:** in production they run in the `sweeper` container (`manage.py run_sweeps`), not the runserver thread or separate crons. It also runs the daily `purge_old_personal_data`.
- **CI coverage:** the `Production stack smoke test` job builds the real images, boots them with production settings, and checks:
  - every site over HTTPS, and HTTP → HTTPS redirect
  - `/admin/` returns 404
  - no datastore ports on the host
  - `check --deploy`
  - backup + `pg_restore --list`

## Live updates & feature flags

Details are in CLAUDE.md "Live updates & feature flags". Founder steps:

### Feature flags
Django admin → **Feature flags** → add `key` (e.g. `group-orders-v2`), audience and percentage,
then tick **enabled**. In code: `useFeature('group-orders-v2')` in any of the three apps, or
`flag_enabled('group-orders-v2', request.user)` in the backend. Apps pick changes up within
~5 minutes, or on the next focus. **Never use a flag to protect anything.** The endpoint is
public, and server-side checks stay authoritative.

### One-time: the signing key (before the first store build)
1. `backend/.venv/bin/python scripts/live_update.py keygen --out ~/.cubeats/live-update.key`
   (refuses paths inside the repo). It prints the **public** key.
2. Put the private key file in your password manager. Never commit it, and never copy it to
   the server. Lose it and you can only ship live updates again after a store release with a
   new public key. Leak it and anyone who can also serve files from `api.cubeats.de/bundles/`
   can push code to the app: rotate by shipping a store release with a new key.
3. Paste the public key into `frontend/student-app/capacitor.config.ts`
   (`LIVE_UPDATE_PUBLIC_KEY`) and commit. Empty = live updates off.
4. For CI or another machine, `LIVE_UPDATE_SIGNING_KEY` (base64 of the 32-byte seed) works
   instead of the file.

### Publishing an update
```bash
scripts/publish-web-bundle.sh --key-file ~/.cubeats/live-update.key            # builds + signs
rsync -av --exclude latest.json deploy/bundles/student/ cubeats@<server>:~/cub-eats/deploy/bundles/student/
rsync -av deploy/bundles/student/latest.json cubeats@<server>:~/cub-eats/deploy/bundles/student/
python scripts/live_update.py verify --bundles deploy/bundles/student --public-key <public key>
```
- Upload `latest.json` **last**, so devices never see a manifest whose files aren't there yet.
- Version defaults to a UTC timestamp. `--min-native-version X` marks a bundle that needs native
  app ≥ X (anything using a new plugin/permission). Older apps skip it.
- Installed apps download it in the background on start or resume, and switch on their **next
  cold start**.

### Rollback
- **Automatic:** a bundle that doesn't call `notifyAppReady` within 10 s of start (crash, white
  screen, error boundary), or whose app is killed before that, is marked bad on that device. The
  app goes back to the previous good bundle (or the built-in one) and never retries that version.
- **Manual (bad but not crashing):** publish the previous code again as a **new** version, since
  sequences only go up. Example: `git checkout <good commit>`, then publish. Re-pointing
  `latest.json` at an old version does nothing, because devices refuse a lower sequence.
- **Kill switch:** empty `deploy/bundles/student/` on the server. Devices keep what they have;
  nothing new is offered.

### Before every App Store / Play submission
1. Build the store binary from a **published** dist, so the built-in bundle carries its
   version/sequence (`cubeats-bundle.json`). Otherwise the first live update after install looks
   like "newer than built-in" even if it's older:
   `scripts/publish-web-bundle.sh --key-file … --version <x>`, then
   `cd frontend/student-app && npx cap sync`.
2. Check `capacitor.config.ts` has the real `publicKey` and the `https://api.cubeats.de/bundles/student`
   URL, and that `LIVE_UPDATE_URL`/`LIVE_UPDATE_PUBLIC_KEY` are **not** set in your shell when
   running `cap sync` (they override the file, for simulator tests only).
3. Make a Release build. It refuses plain-http update URLs; Debug builds allow 127.0.0.1 only.
4. App Review (Apple DPLA §3.3.1(B), Guideline 2.5.2): live updates are for fixes and changes
   within the food-ordering app. Never use them to add a different kind of feature, or to
   switch on something that was hidden from review.
5. Bump the native version (`MARKETING_VERSION` / `versionName`) when the release adds native
   code, and publish later bundles that need it with `--min-native-version`.

### Not verified yet (do before relying on it)
- **Android:** nothing ran on a device or emulator. There's no Android SDK here; the plugin
  compiles only against signature stubs. The pure-Java core is tested with `javac`. To-do with
  Android Studio: build, publish to an emulator over https (or allow cleartext for 127.0.0.1 in
  a debug network-security config), check download → relaunch → confirm → timeout rollback.
- **iOS: verified in the simulator only.** This used the iPhone 17 Pro simulator (iOS 27.3,
  Xcode 27.3) with a Debug build and bundles served over http from 127.0.0.1 using a throwaway
  test key. Each step behaved as designed:
  1. The built-in bundle starts and calls notifyAppReady.
  2. A newly published v1 downloads, is verified, and is staged.
  3. On the next launch v1 runs as a trial and is confirmed.
  4. A deliberately broken v2 is downloaded, then rolled back to v1 automatically about 10 s into
     its trial. v2 is marked bad, deleted, and never downloaded again.
  5. A later good v3 replaces v1, and v1 is cleaned up.
  6. A bundle with one tampered file is rejected (hash mismatch) and nothing is installed.
  7. A latest.json signed with another key is rejected before any file is fetched.
  8. A new native build (build number bump) resets to the built-in bundle.

  **Still to do on a real iPhone:**
  - A Release build fetching from `https://api.cubeats.de/bundles/student` through Caddy.
  - Killing the app before it confirms a bundle. The app confirms in under 0.3 s, so this was
    only covered by unit-level state tests.

## iOS Live Activity & widget — founder checklist

Details: `CLAUDE.md` → "iOS Live Activity & widget".

**1. Xcode (free, simulator only).**
- `cd frontend/student-app && npm run build && npx cap copy ios`, then open `ios/App/App.xcodeproj`.
  (`npx cap copy`, not `cap sync`: sync rewrites `CapApp-SPM/Package.swift`, harmless but noisy.)
- The `CUBEatsWidgetExtension` target is already in the project. Signing & Capabilities: pick your
  team (or none for the simulator) on **both** targets. Both already carry the App Group
  `group.com.cubeats.student`; if Xcode shows it red, click "+" next to it so Xcode registers it.
- Build/run the **App** scheme on an iPhone 15 Pro (or newer) simulator — Dynamic Island.
- If the target ever fails to load: see the fallback steps in `CLAUDE.md` (recreate with
  File → New → Target → Widget Extension, drop in `CUBEatsWidget/*.swift` + `Shared/*.swift`).
- No-Xcode checks: `ios/App/Checks/run_checks.sh`.

**2. Test plan in the simulator (no paid account needed).**
- Point the app at a local backend: build with `VITE_API_BASE_URL=http://localhost:8000`
  (`VITE_WS_BASE_URL=ws://localhost:8000`) and run the backend.
- Place an order, open its tracking screen → a Live Activity appears (swipe down for the Lock
  Screen / press Home to see the Dynamic Island). Accept it on the dashboard with "20 min" →
  "Being prepared · Ready around …"; "+10 min" → time moves; dispatch → "Out for delivery" +
  countdown; mark delivered → "Delivered", gone after 30 min. Refuse / cancel / let one expire →
  ends with the red state.
- Long-press the Home Screen → "+" → CUB Eats → add small and medium: active order while one is
  running; after delivery "Order again from <restaurant>" → tap opens that menu. Tap the Live
  Activity → opens the order.
- No backend: `xcrun simctl launch booted com.cubeats.student -CUBDemoLiveActivity` (DEBUG
  builds), later `-CUBDemoEnd`. `-CUBOpenPath /orders/<id>` (DEBUG) opens a screen directly;
  add `--terminate-running-process` if the app is already running, or the args are ignored.
- Already done once (iOS 27.3 simulator, local backend): placed → confirmed → out for delivery →
  delivered in the Dynamic Island, and the widget data switching to "Order again". Still to do by
  hand: Lock Screen, expanded island, adding the widget to the Home Screen.
- Settings → CUB Eats → Live Activities off → the app keeps working, nothing starts.
- Expected limitation: with the app fully closed, the activity/widget freeze at the last state
  until push-to-update is live (step 3).

**3. Push-to-update (needs the paid Apple Developer Program, $99/yr — on hold).**
- App target → Signing & Capabilities → + **Push Notifications** (adds `aps-environment`). Nothing
  else in the app changes: the plugin already requests `pushType: .token` and falls back today.
- developer.apple.com → Certificates, IDs & Profiles → **Keys** → + → enable **Apple Push
  Notifications service (APNs)** → download the `.p8` (once!), note the **Key ID** and your
  **Team ID**. Store the `.p8` like the other production secrets (never in git).
- **Add the missing dependency:** `httpx[http2]` (pulls `h2`, `hpack`, `hyperframe`; APNs only
  speaks HTTP/2) to `backend/requirements.txt`, regenerate `requirements.lock` (HANDOFF §6),
  rebuild the image. Today `apps/liveactivities/apns.get_transport()` logs "no HTTP/2 client" and
  skips; the test `test_this_environment_has_no_http2_stack` will start failing once it is
  installed — then delete that test.
- Env: `LIVE_ACTIVITY_PUSH_ENABLED=true`, `APNS_KEY_ID`, `APNS_TEAM_ID`,
  `APNS_AUTH_KEY_PATH` (or `APNS_AUTH_KEY`), `APNS_USE_SANDBOX=true` for Xcode/debug builds,
  `false` for TestFlight/App Store.
- Verify: run on a device (or an Apple-silicon simulator), start a tracking screen, check a
  `LiveActivityToken` row appears in admin, then close the app and accept/dispatch from the
  dashboard — the Lock Screen must update. Apple's sample `curl --http2` against
  `api.sandbox.push.apple.com` (in their ActivityKit push article) is a quick manual check;
  Console.app processes `liveactivitiesd` / `apsd` / `chronod` show device-side errors.
