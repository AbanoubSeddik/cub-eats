# CUB Eats — privacy notes (input for the privacy policy)

> **Not legal advice.** This is an engineering inventory of what personal data the code collects,
> where it goes and how long it stays, written so the founder (and whoever drafts the GDPR privacy
> policy / records of processing) doesn't have to reverse-engineer it. Have the actual policy, the
> legal bases and the processor agreements checked by someone qualified in German/EU data
> protection law before the pilot. Facts below are as of the code at the time of writing — re-check
> when features change.

## 1. Who is affected and what is stored

| Person | Data | Where (model) | Why |
|---|---|---|---|
| Student | Mobile phone number | `Student.phone_number` | Login (SMS one-time code); restaurant/driver call on arrival |
| Student | Name (optional) | `Student.name` | Shown to restaurant/driver; group-order display name |
| Student | Login sessions (random token, created time) | `StudentSession` | Staying logged in, per device |
| Student | Orders: restaurant, items, notes, prices, payment method, timestamps, status history | `Order`, `OrderItem`, `OrderStatusEvent` | Fulfilling the order; restaurant accounting; disputes |
| Student | Drop-off: a fixed campus point **or** a custom address / map pin (lat/lng) | `Order.drop_point` / `custom_address`, `custom_lat/lng` | Delivery |
| Student | Referral code, referrals made/received, free-fee credits | `Student`, `Referral` | Referral programme |
| Student | Notification preferences, Web Push subscription (push-service URL + keys) | `Student`, `PushSubscription` | Order-status and (opt-in) promotional push |
| Student | Group-order membership and cart lines | `apps.groups` models | Shared cart |
| Student | Stripe PaymentIntent id, payment status | `Order`, `PaymentAttempt` | Charging the service fee / "Pay now", refunds |
| Restaurant | Name, photos, menu, deals, slots; **alert phone** (often the owner's personal mobile) | `Restaurant` etc. | Operating the shop; missed-order SMS |
| Restaurant | Stripe Connect account id and status flags | `Restaurant.stripe_*` | Payouts (Stripe holds the KYC data, not us) |
| Driver | Name, access token | `Driver` | Dispatch |
| Driver | **Live GPS position** (latest point only, no history) | `Driver.last_lat/last_lng/last_location_at` | Live map for the student and restaurant during a delivery |
| Admin | Django admin user, failed-login records (username, IP, user agent, time) | `auth.User`, `axes.AccessAttempt` | Admin access; brute-force lockout |

Not collected: email addresses, passwords for students/restaurants/drivers, card numbers (entered
into Stripe's own iframe, never reach our servers), contacts, background location.

## 2. Who can see what (inside the product)

- **Restaurant dashboard** (its own orders only): student name + phone on active orders. In the
  History tab the phone is **masked** for orders older than `DASHBOARD_PHONE_VISIBLE_DAYS` (default
  7) and can't be searched by phone after that; items/notes/drop-off/decline message stay visible.
- **Driver app** (only orders assigned to that driver, while active): student name, phone,
  drop-off.
- **Student**: only their own orders/profile. Public order-tracking data never contains phone
  numbers. Group members see each other's display name and cart lines, never phone numbers.
- **Live driver position** is only stored while the driver has an order `out_for_delivery`, is shown
  only to that order's student and the restaurant, and is **deleted** when the driver's last active
  order is delivered or unassigned.
- **Founder (Django admin)**: everything. Admin access should be IP-restricted (HANDOFF §9).

## 3. Processors / third parties (data leaves our servers)

| Service | What it receives | Triggered by | Notes for the policy |
|---|---|---|---|
| **Twilio Verify** (Twilio Inc., US) | Student phone number; the code they type | Login | SMS one-time codes. US transfer → check Twilio's DPA/SCCs. |
| **Twilio Messaging** | Restaurant `alert_phone` + "order #ABC123 waiting" text | Missed-order escalation | No student data in the SMS. |
| **Stripe** (Stripe Payments Europe Ltd. / Stripe Inc.) | Payment card data (directly from the student's browser into Stripe Elements), amounts, our internal student/restaurant/group **ids** as PaymentIntent metadata (no names/phones) | Checkout, capture, refunds; Connect onboarding (restaurant owners give KYC data to Stripe directly) | For Connect, Stripe is processor for us and independent controller for KYC. Restaurants are merchant of record for "Pay now" food payments. |
| **komoot Photon** (photon.komoot.io, public instance) | The address text a student types / the coordinates of a dropped pin, plus their IP and browser headers | Custom drop-off search / reverse geocoding (called **directly from the student's browser**) | Public free service; no agreement in place. Consider self-hosting Photon or a contracted geocoder before scale. |
| **OpenStreetMap tile servers** (OSMF, UK) | Map tile requests (implying the viewed area) + IP/user agent | Every map view (student, dashboard, driver) | Public tile usage policy; swap to a contracted tile provider (MapTiler, Stadia) for scale. |
| **Web Push services** — Google FCM (Chrome/Android), Mozilla autopush (Firefox), Apple (Safari/iOS) | An encrypted push message + the subscription endpoint; payload text like "Order #ABC123 is on its way" | Order status pushes; opt-in promotional pushes | Payload is end-to-end encrypted to the device (VAPID/Web Push encryption), but the push service sees timing/metadata. |
| **Google Maps** (driver app) | Drop-off coordinates in the "Open in Google Maps" link | Only when the driver taps it | Opens Google's app/site under the driver's own Google terms. |
| **WhatsApp** (restaurant share link) | Nothing from us — the dashboard opens `wa.me` with a prefilled public link | Restaurant staff choose to share | — |
| **Hosting provider** (not chosen yet) | Everything in the database, backups, logs (IPs) | — | Pick an EU region; sign a DPA. |

Fonts are self-hosted (no Google Fonts). No analytics/tracking SDKs are included.

## 4. Retention (what the code enforces)

| Data | Retention | Mechanism |
|---|---|---|
| Custom address + pin coordinates, item notes, decline messages / status-event reasons, group-cart notes | Wiped from orders older than `PERSONAL_DATA_RETENTION_MONTHS` (default **6**) | `manage.py purge_old_personal_data`, daily cron (HANDOFF §9) |
| Student login sessions | Expire after `STUDENT_SESSION_TTL_DAYS` (default **30**) of inactivity; expired rows deleted. Optional absolute cap `STUDENT_SESSION_MAX_AGE_DAYS` (default **0** = off) | same command |
| Driver GPS position | Deleted when the round ends | `apps/core/privacy.clear_driver_position_if_idle` |
| Phone number in restaurant history | Masked after `DASHBOARD_PHONE_VISIBLE_DAYS` (default **7**) | `DashboardOrderHistoryView` |
| Orders (items, prices, totals, status, timestamps) | Kept — restaurants' end-of-day/accounting reports and German commercial/tax retention may require years (confirm the period with a tax adviser) | not purged |
| Student account (phone, name, referral data) | Until the account is deleted | **No self-service deletion yet** — handle Art. 17 requests manually in admin (anonymise phone/name; orders are `PROTECT`ed, so don't hard-delete the student) |
| Admin failed-login records | Until reset | `manage.py axes_reset` periodically |
| Server logs | Depends on hosting | Tokens are redacted from request logs (`config/logging_filters.py`) |

## 5. Open items for the founder

- Write the privacy policy and an in-app link to it (student app login screen + Profile; dashboard).
- Decide legal bases (contract for ordering/login; consent for promotional push — the app already
  defaults promotional push to **off** and asks explicitly).
- Data-subject requests: export and deletion are manual today (admin). Decide whether to build a
  "delete my account" button.
- Processor agreements: Twilio, Stripe, hosting; decide on Photon/OSM (public services, no DPA).
- Records of processing (Art. 30) — the tables above are a starting point.
- Restaurants and drivers see student phone numbers: tell restaurants in the onboarding terms that
  they may only use them for the delivery.
