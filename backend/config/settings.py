import sys
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
ROOT_DIR = BASE_DIR.parent  # repo root

env = environ.Env()
env_file = ROOT_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(str(env_file))

# Security / production hardening (H5): DEBUG is OFF unless explicitly
# enabled (local dev sets DJANGO_DEBUG=True in .env — see .env.example),
# and there is no fallback SECRET_KEY at all. The production-config system
# check (apps/core/checks.py) additionally rejects weak/example keys,
# placeholder credentials etc. whenever DEBUG is off.
DEBUG = env.bool("DJANGO_DEBUG", default=False)
# The env-configured value, kept separately because Django's test runner
# forces settings.DEBUG = False at runtime — see apps/core/checks.py.
DEBUG_CONFIGURED = DEBUG
SECRET_KEY = env("DJANGO_SECRET_KEY", default="")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY is not set. For local development copy .env.example to .env "
        "(it contains a dev-only key); in production set a real random key "
        "(python -c \"import secrets; print(secrets.token_urlsafe(64))\")."
    )
# 10.0.2.2 is the Android emulator's alias for the host machine's localhost
# (its own loopback address maps to the emulator itself, not the host) — the
# student app running inside the Capacitor Android emulator hits the backend
# at http://10.0.2.2:8000, so the Host header it sends needs to be allowed
# here. No iOS equivalent needed: the iOS Simulator shares the host's
# network stack, so plain "localhost" already covers it.
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "10.0.2.2"])

INSTALLED_APPS = [
    # Must precede django.contrib.staticfiles so `manage.py runserver` uses
    # Daphne (ASGI, serves WebSocket) instead of Django's plain WSGI dev
    # server, which would silently accept HTTP only.
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "rest_framework",
    "corsheaders",
    # Admin login brute-force protection (lockout after repeated failures).
    "axes",
    "apps.core",
    "apps.locations",
    "apps.restaurants",
    "apps.students",
    "apps.orders",
    "apps.payments",
    "apps.groups",
    "apps.metrics",
    "apps.restaurants.menu_import",

    "apps.feedback",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Must be last (django-axes docs): turns a locked-out login into a 429.
    "axes.middleware.AxesMiddleware",
]

# django-axes: AxesStandaloneBackend must come first so a locked-out
# username/IP pair is rejected before the password is even checked.
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": env.db_url(
        "DATABASE_URL",
        # 127.0.0.1, not "localhost" — see .env.example for why (IPv6/::1
        # loopback binding is unreliable with Docker Desktop on macOS).
        default="postgres://cubeats:cubeats_dev_password@127.0.0.1:5432/cubeats",
    )
}

REDIS_URL = env("REDIS_URL", default="redis://127.0.0.1:6379/0")

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [REDIS_URL],
        },
    }
}

# Backs DRF's throttle state (see apps/students/throttling.py,
# apps/orders/throttling.py) — needs to be shared across processes/workers,
# so the plain per-process default (LocMemCache) isn't good enough once
# this runs as more than a single `manage.py runserver`. Django's built-in
# Redis backend (no extra package beyond the `redis` client already
# installed for Channels) — a separate DB index (/1, not /0) from
# CHANNEL_LAYERS above, so cache keys and channel-layer keys can never
# collide on the same Redis instance.
CACHE_URL = env("CACHE_URL", default="redis://127.0.0.1:6379/1")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": CACHE_URL,
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
# `manage.py collectstatic` target (admin CSS/JS) — served by the reverse
# proxy/CDN in production, never by Django. Gitignored.
STATIC_ROOT = BASE_DIR / "staticfiles"

# Restaurant/MenuItem image uploads (see apps/restaurants/models.py). Served
# via Django itself in dev (config/urls.py adds the static() helper only
# when DEBUG is True) — a real deployment would front this with nginx/S3/a
# CDN instead, not Django's dev-only static serving.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Upload limits (M4). Image uploads are validated + re-encoded in
# apps/core/images.py (<= MAX_IMAGE_UPLOAD_BYTES, JPEG/PNG/WebP only, EXIF
# stripped). DATA_UPLOAD_MAX_MEMORY_SIZE caps non-file request bodies
# (JSON, form fields) — every real payload here is a few KB. Files larger
# than FILE_UPLOAD_MAX_MEMORY_SIZE are spooled to a temp file instead of
# RAM (Django's default 2.5 MB; kept explicit because that's exactly the
# path that used to 500 — see the "M4" note in CLAUDE.md). The reverse
# proxy should also cap the whole request (e.g. nginx client_max_body_size
# 8m) so oversized bodies are rejected before reaching Django at all.
MAX_IMAGE_UPLOAD_BYTES = env.int("MAX_IMAGE_UPLOAD_BYTES", default=5 * 1024 * 1024)
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = int(2.5 * 1024 * 1024)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    # Deny by default: a view that doesn't declare permission_classes is
    # unreachable. Intentionally public views say AllowAny explicitly, and
    # apps/core/tests/test_route_walk.py fails for any route that is
    # reachable unauthenticated without being on its public allowlist.
    "DEFAULT_PERMISSION_CLASSES": ["apps.core.permissions.DenyByDefault"],
    # Coarse backstop on every endpoint (apps/core/throttling.py); views with
    # their own throttle_classes (OTP, order placement, groups) replace it
    # with their stricter scoped limit.
    "DEFAULT_THROTTLE_CLASSES": [
        "apps.core.throttling.AnonBurstThrottle",
        "apps.core.throttling.PrincipalBurstThrottle",
    ],
    # How many reverse proxies sit in front of Django — DRF then takes the
    # client IP from X-Forwarded-For accordingly. 0 = use REMOTE_ADDR only
    # (a client-supplied X-Forwarded-For can't dodge throttles).
    "NUM_PROXIES": env.int("TRUSTED_PROXY_COUNT", default=0),
    "DEFAULT_THROTTLE_RATES": {
        # Generous: campus Wi-Fi puts many students behind few IPs, and the
        # public menu endpoints are fetched unauthenticated.
        "anon_burst": env("DRF_THROTTLE_ANON_RATE", default="600/min"),
        "principal_burst": env("DRF_THROTTLE_PRINCIPAL_RATE", default="1200/min"),
        "otp_request": "3/hour",
        "order_placement": "10/hour",
        # Group orders (apps.groups): creating a group, and editing its
        # shared cart (each edit fans out a WS push to every member, so
        # it's worth a cap well above any real use).
        "group_create": "10/hour",
        "group_cart": "120/min",
        # PaymentIntent creation (solo + group): per student and, as a
        # backstop, per client IP — card-testing protection (see CLAUDE.md
        # "Security hardening: payments & order input"). The IP rate is
        # higher because campus Wi-Fi NATs many students behind one IP.
        "payment_intent": env("PAYMENT_INTENT_RATE_STUDENT", default="10/hour"),
        "payment_intent_ip": env("PAYMENT_INTENT_RATE_IP", default="60/hour"),
    },
}

# Vite dev server origins for the student PWA (5173) / restaurant dashboard
# (5174), plus the two origins the student app's Capacitor WebView sends
# once it's running as a native shell instead of a browser tab:
# capacitor://localhost on iOS, http://localhost (no port — it's a virtual
# server, not a real one) on Android. The restaurant dashboard stays
# web-only (see CLAUDE.md), so it never needs either of these.
CORS_ALLOWED_ORIGINS = env.list(
    "CORS_ALLOWED_ORIGINS",
    default=[
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:5174", "http://127.0.0.1:5174",
        # frontend/driver-app (Driver flow Stage 3) — same reasoning as the
        # restaurant dashboard's own origin above, just a third dev server.
        "http://localhost:5175", "http://127.0.0.1:5175",
        # Capacitor 8 serves the Android shell from https://localhost
        # (older Capacitor: http://localhost) — both kept for dev.
        "capacitor://localhost", "https://localhost", "http://localhost",
    ],
)

# --- Stripe (service fee + Stripe Connect "Pay now" — see CLAUDE.md's
# "Online payment (Stripe Connect)" section) ---
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
STRIPE_PUBLISHABLE_KEY = env("STRIPE_PUBLISHABLE_KEY", default="")
# Signing secret of the platform webhook endpoint (payment_intent.*).
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")
# Signing secret of the *Connect* webhook endpoint (account.updated for
# connected accounts is delivered there). Optional: `stripe listen` signs
# both kinds with one secret, so in local dev STRIPE_WEBHOOK_SECRET alone
# is enough. Blank/placeholder secrets are ignored; with none usable the
# webhook rejects every request (fails closed).
STRIPE_CONNECT_WEBHOOK_SECRET = env("STRIPE_CONNECT_WEBHOOK_SECRET", default="")
# The platform service fee — one amount for every payment method (cash,
# card on delivery, or paid in the app). Deliberately never varied by
# payment method: a card-specific surcharge is banned in Germany/EU
# (§270a BGB / PSD2), and the platform's Stripe processing cost on "Pay
# now" orders comes out of this same fee instead.
SERVICE_FEE_CENTS = env.int("SERVICE_FEE_CENTS", default=75)
SERVICE_FEE_CURRENCY = env("SERVICE_FEE_CURRENCY", default="eur")
# Stripe's minimum charge in EUR — a "Pay now" total below this (e.g. a
# 100%-off deal plus a referral credit) can't be charged online.
STRIPE_MINIMUM_CHARGE_CENTS = 50
# An authorized PaymentIntent that still has no order after this long
# (student closed the tab between authorizing and placing) gets its
# authorization released by the background sweep
# (payments.services.release_abandoned_authorizations) instead of
# holding money on the card for Stripe's 7-day authorization window.
PAYMENT_ABANDONED_AUTH_MINUTES = env.int("PAYMENT_ABANDONED_AUTH_MINUTES", default=15)

# Order input bounds (every order-creating path, incl. group carts and
# "Pay now" intent creation) — validated before any payment is created or
# used, so oversized input is a 400, never a 500 after authorization.
ORDER_MAX_LINES = env.int("ORDER_MAX_LINES", default=50)
ORDER_MAX_LINE_QUANTITY = env.int("ORDER_MAX_LINE_QUANTITY", default=20)
ORDER_NOTES_MAX_LENGTH = 200
ORDER_ADDRESS_MAX_LENGTH = 255  # = Order.custom_address max_length

# Never let the test suite reach the real Stripe API, whatever .env holds:
# with a placeholder key, stripe_client fails fast without a network call
# (tests mock the calls they exercise).
if len(sys.argv) > 1 and sys.argv[1] == "test":
    STRIPE_SECRET_KEY = "sk_test_placeholder_tests"
    STRIPE_WEBHOOK_SECRET = ""
    STRIPE_CONNECT_WEBHOOK_SECRET = ""

# How long an order can sit in `placed` before the background sweep
# auto-expires it (see apps/orders/scheduler.py) — 8 minutes per the
# project's original design note. Both configurable so a shrunk value can
# be dropped in for testing without touching code.
ORDER_EXPIRY_MINUTES = env.int("ORDER_EXPIRY_MINUTES", default=8)
ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS = env.int("ORDER_EXPIRY_SWEEP_INTERVAL_SECONDS", default=30)

# Missed-order escalation (see CLAUDE.md's "Missed-order escalation"
# section). An order still `placed` after ESCALATION_ALARM_SECONDS makes the
# restaurant dashboard sound a repeating alarm (client-side; the value is
# served to the dashboard via GET /api/dashboard/alert-settings/); after
# ESCALATION_SMS_SECONDS the backend sweep sends ONE SMS to the
# restaurant's alert_phone. Both must stay below ORDER_EXPIRY_MINUTES * 60
# or the order expires before anyone is alerted — enforced by a Django
# system check (apps/orders/checks.py), so `manage.py check`/runserver fail
# loudly on a misconfiguration instead of silently never escalating.
ESCALATION_ALARM_SECONDS = env.int("ESCALATION_ALARM_SECONDS", default=60)
ESCALATION_SMS_SECONDS = env.int("ESCALATION_SMS_SECONDS", default=120)

# Restaurant self-service Analytics tab (see CLAUDE.md) — the lookback
# window for the "most-ordered items" stock-planning view. Configurable so
# a restaurant with sparse order history can be shown a wider window
# without a code change.
ANALYTICS_TOP_ITEMS_WINDOW_DAYS = env.int("ANALYTICS_TOP_ITEMS_WINDOW_DAYS", default=30)

# Public origin of the student app — used to build each restaurant's
# "Order on CUB Eats" share link (<this>/r/<slug>, see CLAUDE.md's
# "Restaurant share link" section), returned to the dashboard by
# GET /api/dashboard/me/ so the frontend never hardcodes it. Must be the
# URL students actually open (the real deployed domain in production, a
# tunnel hostname when testing on phones); trailing slash is tolerated.
STUDENT_APP_BASE_URL = env("STUDENT_APP_BASE_URL", default="http://localhost:5173").rstrip("/")

# Public origin of the restaurant dashboard — Stripe Connect onboarding's
# return/refresh URLs (<this>/manage?stripe=return|refresh) point back
# here. Same "must be the real deployed origin" caveat as above.
DASHBOARD_APP_BASE_URL = env("DASHBOARD_APP_BASE_URL", default="http://localhost:5174").rstrip("/")

# Group orders / shared cart (apps.groups) — abuse/limit knobs. Idle
# expiry keys on the group's last activity (any join or cart change), and
# is swept by the same background thread as order expiry
# (apps/orders/scheduler.py) plus lazily on every access.
GROUP_MAX_MEMBERS = env.int("GROUP_MAX_MEMBERS", default=10)
GROUP_IDLE_EXPIRY_MINUTES = env.int("GROUP_IDLE_EXPIRY_MINUTES", default=120)
GROUP_MAX_OPEN_HOSTED = env.int("GROUP_MAX_OPEN_HOSTED", default=3)
# Never above the order bounds: a locked cart must pass checkout's normal
# order validation.
GROUP_MAX_CART_LINES = min(env.int("GROUP_MAX_CART_LINES", default=ORDER_MAX_LINES), ORDER_MAX_LINES)
GROUP_MAX_LINE_QUANTITY = min(env.int("GROUP_MAX_LINE_QUANTITY", default=ORDER_MAX_LINE_QUANTITY), ORDER_MAX_LINE_QUANTITY)

# --- Custom student location (see CLAUDE.md's "Custom student location"
# section) — un-defers the original "no free-text other address" MVP
# decision. CAMPUS_CENTER_LAT/LNG default to the same point already
# hardcoded as CampusMap.tsx's CAMPUS_CENTER (verified to match: it's the
# centroid of the 4 colleges' own anchor points) — kept configurable here
# so the two never need to silently drift if the campus reference point is
# ever revisited, without forcing a frontend deploy in lockstep.
# MAX_CUSTOM_LOCATION_DISTANCE_KM is enforced server-side in
# OrderCreateSerializer — the authoritative check; client-side distance
# math (lib/geo.ts) is immediate-feedback UX only, same "never trust the
# client for the actual decision" posture as Stripe amount verification.
CAMPUS_CENTER_LAT = env.float("CAMPUS_CENTER_LAT", default=53.1673)
CAMPUS_CENTER_LNG = env.float("CAMPUS_CENTER_LNG", default=8.6547)
MAX_CUSTOM_LOCATION_DISTANCE_KM = env.float("MAX_CUSTOM_LOCATION_DISTANCE_KM", default=15.0)

# --- SMS OTP (Twilio Verify — see apps/students/otp_client.py) ---
TWILIO_ACCOUNT_SID = env("TWILIO_ACCOUNT_SID", default="")
TWILIO_AUTH_TOKEN = env("TWILIO_AUTH_TOKEN", default="")
TWILIO_VERIFY_SERVICE_SID = env("TWILIO_VERIFY_SERVICE_SID", default="")
# Sender for plain outbound SMS (missed-order escalation — see
# apps/orders/sms_client.py): a Twilio phone number in E.164 or a Messaging
# Service SID (MG...). Empty/placeholder = SMS is logged, not sent.
TWILIO_SMS_FROM = env("TWILIO_SMS_FROM", default="")

# --- Web Push (VAPID) — see apps/students/push.py and CLAUDE.md's "Rush
# hour alerts + Deals/Offers" section. Distinct from the paused native-push
# Capacitor track: free, no Apple Developer account, works via the
# browser's own Push API. VAPID_PRIVATE_KEY/VAPID_PUBLIC_KEY are a real
# generated EC key pair (see .env.example for how to regenerate); the
# public key is served to the frontend as the applicationServerKey via
# PushConfigView, mirroring how the Stripe publishable key/service fee are
# exposed. VAPID_SUBJECT must be a mailto: or https: URL identifying the
# sender, per the VAPID spec — push services use it to contact the app
# operator if a subscription is misbehaving.
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", default="")
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", default="")
VAPID_SUBJECT = env("VAPID_SUBJECT", default="mailto:admin@cubeats.app")

# Defence in depth for connection/request logs: no bearer token is ever put
# in a URL any more (HTTP uses the Authorization header, WebSockets a
# single-use ticket, magic links a #fragment), but RedactTokensFilter still
# scrubs UUID-shaped tokens (e.g. legacy /login/<token> links), group codes
# and ticket=/token= query values from msg, dict args and tuple args.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_tokens": {"()": "config.logging_filters.RedactTokensFilter"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["redact_tokens"],
        },
    },
    "loggers": {
        "django.channels.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

# ============================================================================
# --- Security hardening: student auth / SMS / push (BEGIN) ---
# See CLAUDE.md "Security hardening: student auth/SMS/push". Kept as one
# appended block (rather than edits scattered through this file) so it
# merges cleanly alongside other concurrent settings changes.

# SMS destinations (apps/students/phones.py). ISO 3166-1 alpha-2 region
# codes, comma-separated. Students may only log in with a number from these
# countries; anything else is a 400 before Twilio is ever called (SMS
# pumping, audit H2). An empty value fails closed (no SMS anywhere).
OTP_ALLOWED_COUNTRY_CODES = env.list("OTP_ALLOWED_COUNTRY_CODES", default=["DE"])
# Restaurant missed-order escalation SMS (Restaurant.alert_phone, audit L3).
# Defaults to the OTP list.
ALERT_PHONE_ALLOWED_COUNTRY_CODES = env.list("ALERT_PHONE_ALLOWED_COUNTRY_CODES", default=OTP_ALLOWED_COUNTRY_CODES)

# Global circuit breaker: max OTP SMS sends per local calendar day across
# everyone. Fails closed (503) once reached or if Redis is unreachable.
OTP_DAILY_GLOBAL_CAP = env.int("OTP_DAILY_GLOBAL_CAP", default=500)

# How many reverse proxies sit in front of Django and append to
# X-Forwarded-For. 0 (default) = trust only REMOTE_ADDR, which is correct
# for direct exposure / local dev. Behind exactly one load balancer that
# overwrites/appends XFF, set 1 — otherwise every client shares the LB's IP
# for the per-IP OTP throttle. Without NUM_PROXIES DRF uses the *whole*
# client-supplied X-Forwarded-For header as the identity, which an attacker
# can vary per request to dodge any per-IP limit. setdefault: never
# overrides a value configured elsewhere.
REST_FRAMEWORK.setdefault("NUM_PROXIES", env.int("TRUSTED_PROXY_COUNT", default=0))
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update(
    {
        # otp_request (per normalized phone, 3/hour) is defined above.
        # Per-IP: campus NAT means many students can share one public IP —
        # raise OTP_IP_RATE if real students hit it during a rush.
        "otp_request_ip": env("OTP_IP_RATE", default="10/hour"),
        "otp_verify": env("OTP_VERIFY_RATE", default="10/hour"),
        "otp_verify_ip": env("OTP_VERIFY_IP_RATE", default="10/hour"),
    }
)

# Student sessions (apps/students/models.StudentSession, audit H4): sliding
# expiry — a session dies after this many days *without use*. last_used_at/
# expires_at are refreshed at most once per TOUCH_INTERVAL per session so
# authenticated reads don't each cost a DB write.
STUDENT_SESSION_TTL_DAYS = env.int("STUDENT_SESSION_TTL_DAYS", default=30)
STUDENT_SESSION_TOUCH_INTERVAL_SECONDS = env.int("STUDENT_SESSION_TOUCH_INTERVAL_SECONDS", default=3600)

# Web Push endpoint allowlist (apps/students/push_endpoints.py, audit H1
# SSRF). Exact hostnames or "*.suffix" (strict subdomains). Default = the
# real browser push services (FCM, Mozilla, WNS, Apple).
PUSH_ENDPOINT_ALLOWED_HOSTS = env.list(
    "PUSH_ENDPOINT_ALLOWED_HOSTS",
    default=["fcm.googleapis.com", "*.push.services.mozilla.com", "*.notify.windows.com", "web.push.apple.com", "*.push.apple.com"],
)
PUSH_MAX_SUBSCRIPTIONS_PER_STUDENT = env.int("PUSH_MAX_SUBSCRIPTIONS_PER_STUDENT", default=5)

# Happy Hour announcement pushes (DashboardDealsView, audit M7): at most
# this many announcement broadcasts per restaurant per rolling 24h. The deal
# itself always saves; over the limit the push is skipped and the response
# says so (announcement_skipped).
DEAL_ANNOUNCEMENTS_PER_DAY = env.int("DEAL_ANNOUNCEMENTS_PER_DAY", default=2)
# --- Security hardening: student auth / SMS / push (END) ---
# ============================================================================
# ===========================================================================
# BEGIN security hardening: tokens & realtime (WebSocket tickets, origin
# validation, link URLs). See CLAUDE.md "Security hardening: tokens &
# realtime". Kept as one appended block so it merges cleanly.
# ===========================================================================
# Lifetime of a single-use WebSocket ticket (apps/realtime/tickets.py).
# Hard-capped at 60 s in code whatever this says.
WS_TICKET_MAX_AGE_SECONDS = env.int("WS_TICKET_MAX_AGE_SECONDS", default=30)
# How often a connected consumer re-validates its principal (driver still
# active, token not regenerated, student session still valid, still a group
# member). Revocations are also pushed immediately; this is the backstop.
WS_AUTH_RECHECK_SECONDS = env.int("WS_AUTH_RECHECK_SECONDS", default=30)
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["ws_ticket"] = env("WS_TICKET_RATE", default="60/min")

# Origins allowed to open a WebSocket (config/asgi.py wraps the router in
# channels' OriginValidator; a browser on any other site — or a request
# with no Origin header — is refused at the handshake). The same origins as
# CORS, plus the Capacitor WebView origins: capacitor://localhost (iOS),
# https://localhost (Android, Capacitor >= 6 default androidScheme
# "https"; the student app is on Capacitor 8). http://localhost (legacy
# androidScheme "http") is deliberately not added — the app doesn't use it,
# and the production check (cubeats.E014) rejects plain-http origins.
# Override with WS_ALLOWED_ORIGINS when deploying (scheme://host[:port]).
_CAPACITOR_ORIGINS = ["capacitor://localhost", "https://localhost"]
WS_ALLOWED_ORIGINS = env.list(
    "WS_ALLOWED_ORIGINS",
    default=list(dict.fromkeys([*CORS_ALLOWED_ORIGINS, *_CAPACITOR_ORIGINS])),
)

# Where the driver app lives — used to build the magic links returned when a
# restaurant creates a driver or regenerates a driver's link
# (<DRIVER_APP_BASE_URL>/login#t=<token>). The dashboard's own link uses
# DASHBOARD_APP_BASE_URL above.
DRIVER_APP_BASE_URL = env("DRIVER_APP_BASE_URL", default="http://localhost:5175").rstrip("/")
# ===========================================================================
# END security hardening: tokens & realtime
# ===========================================================================

# =============================================================================
# Security / production hardening (H5, M8) — see CLAUDE.md's "Security
# hardening: settings, uploads, privacy" and HANDOFF §9's production
# checklist. Everything below is either env-driven or only applies with
# DEBUG off; apps/core/checks.py refuses to start a DEBUG=False process
# whose config is still dev/placeholder.
# =============================================================================

# Django admin lives at this path (no leading slash, trailing slash
# required). "admin/" is fine for dev; production must pick a non-default
# path (cubeats.E011). Not a security boundary on its own — see HANDOFF §9
# for IP allowlisting / 2FA.
ADMIN_URL = env("DJANGO_ADMIN_URL", default="admin/").strip("/") + "/"

# Same value DRF uses (REST_FRAMEWORK["NUM_PROXIES"]); axes needs it too so
# admin lockouts key on the real client IP, not the proxy's.
TRUSTED_PROXY_COUNT = REST_FRAMEWORK["NUM_PROXIES"]

# django-axes: 5 failed admin logins for the same username *from the same
# IP* lock that pair out for an hour (keying on the pair, not username
# alone, so a stranger can't lock the founder out from elsewhere). Locked
# requests get HTTP 429. Unlock early: `manage.py axes_reset_username <u>`.
AXES_FAILURE_LIMIT = env.int("AXES_FAILURE_LIMIT", default=5)
AXES_COOLOFF_TIME = env.float("AXES_COOLOFF_HOURS", default=1.0)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_IPWARE_PROXY_COUNT = TRUSTED_PROXY_COUNT or None
AXES_IPWARE_META_PRECEDENCE_ORDER = ["HTTP_X_FORWARDED_FOR", "REMOTE_ADDR"] if TRUSTED_PROXY_COUNT else ["REMOTE_ADDR"]

# Privacy / retention (M8).
# Restaurant History tab: student phone numbers on orders older than this
# are masked and not searchable (active orders always show them in full).
DASHBOARD_PHONE_VISIBLE_DAYS = env.int("DASHBOARD_PHONE_VISIBLE_DAYS", default=7)
# purge_old_personal_data (run daily from cron): free-text personal data
# (custom addresses/coordinates, item notes, decline messages, group-cart
# notes) is wiped from orders older than this many months...
PERSONAL_DATA_RETENTION_MONTHS = env.int("PERSONAL_DATA_RETENTION_MONTHS", default=6)
# ...and it deletes every student session past its sliding expiry
# (STUDENT_SESSION_TTL_DAYS above). Optional absolute cap on top: sessions
# created more than this many days ago are deleted even if still in use
# (forces a fresh OTP login). 0 = off (default).
STUDENT_SESSION_MAX_AGE_DAYS = env.int("STUDENT_SESSION_MAX_AGE_DAYS", default=0)

X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True

if not DEBUG:
    from config.security import production_security_settings

    globals().update(production_security_settings(env))

# --- Menu import from photo/PDF with Claude (apps/restaurants/menu_import,
# CLAUDE.md "Menu import from photo/PDF") ---------------------------------
# Blank or placeholder key => the feature is off: the config endpoint says
# enabled=false, uploads get 503 "not_configured", the dashboard hides it.
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")
MENU_IMPORT_MODEL = env("MENU_IMPORT_MODEL", default="claude-opus-5-5")
# Claude Opus 5.5 always thinks adaptively; effort is the depth control
# (API default is medium). medium = the docs' recommended starting point,
# and price accuracy matters more than a few cents here; `low` is the
# cost/latency lever once checked on real menus.
MENU_IMPORT_EFFORT = env("MENU_IMPORT_EFFORT", default="medium")
MENU_IMPORT_DAILY_LIMIT = env.int("MENU_IMPORT_DAILY_LIMIT", default=10)  # per restaurant, rolling 24 h
MENU_IMPORT_TIMEOUT_SECONDS = env.int("MENU_IMPORT_TIMEOUT_SECONDS", default=300)
MENU_IMPORT_MAX_RETRIES = env.int("MENU_IMPORT_MAX_RETRIES", default=1)
MENU_IMPORT_MAX_OUTPUT_TOKENS = env.int("MENU_IMPORT_MAX_OUTPUT_TOKENS", default=32000)
MENU_IMPORT_MAX_ITEMS = env.int("MENU_IMPORT_MAX_ITEMS", default=300)
MENU_IMPORT_MAX_IMAGES = 5
MENU_IMPORT_MAX_IMAGE_MB = 5
MENU_IMPORT_MAX_PDF_MB = 10
MENU_IMPORT_MAX_PDF_PAGES = 20
MENU_IMPORT_MAX_CONCURRENT = env.int("MENU_IMPORT_MAX_CONCURRENT", default=3)  # per process
# A job still "processing" after this long lost its worker (restart) -> failed.
MENU_IMPORT_STALE_MINUTES = env.int("MENU_IMPORT_STALE_MINUTES", default=15)
MENU_IMPORT_RUN_INLINE = False  # tests only: run the job in the request
MENU_IMPORT_API_BASE_URL = env("MENU_IMPORT_API_BASE_URL", default="")
if len(sys.argv) > 1 and sys.argv[1] == "test":
    # Tests mock the client; this guarantees nothing unmocked can reach the
    # real API (or spend money) whatever .env holds.
    ANTHROPIC_API_KEY = ""
    MENU_IMPORT_API_BASE_URL = "http://127.0.0.1:9"
    MENU_IMPORT_MAX_RETRIES = 0

# ===========================================================================
# BEGIN prep time & estimated arrival (see CLAUDE.md "Prep time & estimated
# arrival", apps/orders/eta.py). Kept as one appended block so it merges
# cleanly.
# ===========================================================================
# Straight-line travel speed for arrival estimates — the same 12 km/h the
# student app's live driver ETA assumes (frontend/student-app/src/lib/geo.ts).
ETA_ASSUMED_SPEED_KMH = env.float("ETA_ASSUMED_SPEED_KMH", default=12.0)
# Travel minutes assumed when a restaurant has no pickup location set
# (Restaurant.pickup_lat/lng) — no fake precision from a made-up origin.
ETA_DEFAULT_TRAVEL_MINUTES = env.int("ETA_DEFAULT_TRAVEL_MINUTES", default=10)
# A driver position older than this no longer drives the live estimate.
ETA_DRIVER_POSITION_MAX_AGE_SECONDS = env.int("ETA_DRIVER_POSITION_MAX_AGE_SECONDS", default=120)
# Scheduled (slot) orders: ready_at = max(now + prep, scheduled_for −
# (travel + this slack)) — slack for bagging / batching the trip.
SLOT_READY_SLACK_MINUTES = env.int("SLOT_READY_SLACK_MINUTES", default=5)
# Restaurant adjustments ("+10 min" / "Ready now") per order, total.
READY_TIME_MAX_ADJUSTMENTS_PER_ORDER = env.int("READY_TIME_MAX_ADJUSTMENTS_PER_ORDER", default=6)
# At most one "new ready time" push per order per this many seconds (the WS
# update always goes out; only the push is coalesced).
READY_TIME_PUSH_MIN_INTERVAL_SECONDS = env.int("READY_TIME_PUSH_MIN_INTERVAL_SECONDS", default=300)
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["ready_time_adjust"] = env("READY_TIME_ADJUST_RATE", default="30/min")
# ===========================================================================
# END prep time & estimated arrival

# ===========================================================================
# BEGIN ratings & problem reports (apps/feedback). See CLAUDE.md "Ratings &
# problem reports". Appended block so it merges cleanly.
# ===========================================================================
# A rating can be given up to this many days after delivery, and changed
# for this many hours after it was first given.
FEEDBACK_RATING_WINDOW_DAYS = env.int("FEEDBACK_RATING_WINDOW_DAYS", default=7)
FEEDBACK_RATING_EDIT_HOURS = env.int("FEEDBACK_RATING_EDIT_HOURS", default=24)
# "Problem with my order": up to this many hours after delivery, or — for
# "never arrived" only — once an order has been out for delivery this long.
FEEDBACK_REPORT_WINDOW_HOURS = env.int("FEEDBACK_REPORT_WINDOW_HOURS", default=48)
FEEDBACK_NEVER_ARRIVED_MINUTES = env.int("FEEDBACK_NEVER_ARRIVED_MINUTES", default=45)
# Abuse limits: open reports per student at once, reports per order ever.
FEEDBACK_MAX_OPEN_REPORTS_PER_STUDENT = env.int("FEEDBACK_MAX_OPEN_REPORTS_PER_STUDENT", default=2)
FEEDBACK_MAX_REPORTS_PER_ORDER = env.int("FEEDBACK_MAX_REPORTS_PER_ORDER", default=2)
# Admin flags a reporter with at least this many reports in the last
# FEEDBACK_FLAG_WINDOW_DAYS days.
FEEDBACK_FLAG_REPORTS_THRESHOLD = env.int("FEEDBACK_FLAG_REPORTS_THRESHOLD", default=3)
FEEDBACK_FLAG_WINDOW_DAYS = env.int("FEEDBACK_FLAG_WINDOW_DAYS", default=90)
FEEDBACK_MAX_CREDITS_PER_REPORT = env.int("FEEDBACK_MAX_CREDITS_PER_REPORT", default=3)
FEEDBACK_ANALYTICS_WINDOW_DAYS = env.int("FEEDBACK_ANALYTICS_WINDOW_DAYS", default=30)
# Photos: size cap (checked before decoding), pixel cap (decompression
# bombs), long-edge downscale. Stored outside MEDIA_ROOT — never public.
FEEDBACK_PHOTO_MAX_BYTES = env.int("FEEDBACK_PHOTO_MAX_BYTES", default=5 * 1024 * 1024)
FEEDBACK_PHOTO_MAX_PIXELS = env.int("FEEDBACK_PHOTO_MAX_PIXELS", default=40_000_000)
FEEDBACK_PHOTO_MAX_EDGE = env.int("FEEDBACK_PHOTO_MAX_EDGE", default=2000)
FEEDBACK_PRIVATE_MEDIA_ROOT = env("FEEDBACK_PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media"))
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update(
    {
        "feedback_rating": env("FEEDBACK_RATING_RATE", default="30/hour"),
        "feedback_report": env("FEEDBACK_REPORT_RATE", default="5/hour"),
        "feedback_read": env("FEEDBACK_READ_RATE", default="300/hour"),
    }
)
# ===========================================================================
# END ratings & problem reports

# ===========================================================================
# BEGIN restaurant self-service onboarding (apps/onboarding). See CLAUDE.md
# "Restaurant self-service onboarding". One appended block so it merges
# cleanly alongside other concurrent settings changes.
# ===========================================================================
INSTALLED_APPS += ["apps.onboarding"]
# Default lifetime of a founder-created invite link (the admin form lets
# each invite override it, up to RESTAURANT_INVITE_MAX_DAYS).
RESTAURANT_INVITE_DEFAULT_DAYS = env.int("RESTAURANT_INVITE_DEFAULT_DAYS", default=7)
RESTAURANT_INVITE_MAX_DAYS = env.int("RESTAURANT_INVITE_MAX_DAYS", default=30)
# Per-IP limit shared by the two public invite endpoints (check + redeem).
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["onboarding_invite_ip"] = env("ONBOARDING_INVITE_RATE_IP", default="20/hour")
# ===========================================================================
# END restaurant self-service onboarding
# ===========================================================================

# ===========================================================================
# BEGIN feature flags (apps/features). See CLAUDE.md "Live updates & feature
# flags". One appended block so it merges cleanly.
# ===========================================================================
INSTALLED_APPS += ["apps.features"]
# Server-side cache of the flag table (dropped on every admin save/delete).
FEATURE_FLAG_CACHE_SECONDS = env.int("FEATURE_FLAG_CACHE_SECONDS", default=30)
# How often the frontends re-fetch GET /api/features/ (sent to them).
FEATURE_FLAG_CLIENT_TTL_SECONDS = env.int("FEATURE_FLAG_CLIENT_TTL_SECONDS", default=300)
# ===========================================================================
# END feature flags

# ===========================================================================
# BEGIN iOS Live Activity & widget (apps/liveactivities). See CLAUDE.md
# "iOS Live Activity & widget". One appended block so it merges cleanly.
# ===========================================================================
INSTALLED_APPS += ["apps.liveactivities"]
# Remote push-to-update is OFF unless this is true AND the APNs key is
# configured AND an HTTP/2 client (httpx[http2]) is installed. Off = token
# registration still works, nothing is sent, one log line per change.
LIVE_ACTIVITY_PUSH_ENABLED = env.bool("LIVE_ACTIVITY_PUSH_ENABLED", default=False)
APNS_KEY_ID = env("APNS_KEY_ID", default="")
APNS_TEAM_ID = env("APNS_TEAM_ID", default="")
# The .p8 contents (PEM; literal "\n" allowed) or a path to the file.
# Never commit either.
APNS_AUTH_KEY = env("APNS_AUTH_KEY", default="")
APNS_AUTH_KEY_PATH = env("APNS_AUTH_KEY_PATH", default="")
APNS_BUNDLE_ID = env("APNS_BUNDLE_ID", default="com.cubeats.student")
# Debug/dev builds get sandbox tokens; App Store/TestFlight production ones.
APNS_USE_SANDBOX = env.bool("APNS_USE_SANDBOX", default=True)
# Optional dedicated Fernet key for tokens at rest; default derives one
# from SECRET_KEY (HKDF).
LIVE_ACTIVITY_TOKEN_KEY = env("LIVE_ACTIVITY_TOKEN_KEY", default="")
LIVE_ACTIVITY_MAX_TOKENS_PER_ORDER = env.int("LIVE_ACTIVITY_MAX_TOKENS_PER_ORDER", default=5)
LIVE_ACTIVITY_TOKEN_MAX_AGE_HOURS = env.int("LIVE_ACTIVITY_TOKEN_MAX_AGE_HOURS", default=12)
LIVE_ACTIVITY_STALE_AFTER_MINUTES = env.int("LIVE_ACTIVITY_STALE_AFTER_MINUTES", default=30)
LIVE_ACTIVITY_DISMISS_DELIVERED_MINUTES = env.int("LIVE_ACTIVITY_DISMISS_DELIVERED_MINUTES", default=30)
LIVE_ACTIVITY_DISMISS_FAILED_MINUTES = env.int("LIVE_ACTIVITY_DISMISS_FAILED_MINUTES", default=15)
LIVE_ACTIVITY_PUSH_EXPIRATION_SECONDS = env.int("LIVE_ACTIVITY_PUSH_EXPIRATION_SECONDS", default=3600)
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["live_activity_token"] = env("LIVE_ACTIVITY_TOKEN_RATE", default="30/min")
# ===========================================================================
# END iOS Live Activity & widget
# ===========================================================================
