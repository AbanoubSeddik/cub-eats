import sys
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
ROOT_DIR = BASE_DIR.parent  # repo root

env = environ.Env()
env_file = ROOT_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(str(env_file))

SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-secret-key-change-me")
DEBUG = env.bool("DJANGO_DEBUG", default=True)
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
    "apps.locations",
    "apps.restaurants",
    "apps.students",
    "apps.orders",
    "apps.payments",
    "apps.groups",
    "apps.restaurants.menu_import",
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

# Restaurant/MenuItem image uploads (see apps/restaurants/models.py). Served
# via Django itself in dev (config/urls.py adds the static() helper only
# when DEBUG is True) — a real deployment would front this with nginx/S3/a
# CDN instead, not Django's dev-only static serving.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    # No DEFAULT_THROTTLE_CLASSES here deliberately — throttling is opted
    # into per-view (RequestOtpView, PlaceOrderView) via throttle_classes,
    # not applied blanket-wide to every endpoint (colleges/restaurants/menu
    # reads, dashboard actions, ... don't need it). Rates below are just the
    # scope->rate lookup table those per-view throttle classes read from.
    "DEFAULT_THROTTLE_RATES": {
        "otp_request": "3/hour",
        "order_placement": "10/hour",
        # Group orders (apps.groups): creating a group, and editing its
        # shared cart (each edit fans out a WS push to every member, so
        # it's worth a cap well above any real use).
        "group_create": "10/hour",
        "group_cart": "120/min",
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
        "capacitor://localhost", "http://localhost",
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
GROUP_MAX_CART_LINES = env.int("GROUP_MAX_CART_LINES", default=60)
GROUP_MAX_LINE_QUANTITY = env.int("GROUP_MAX_LINE_QUANTITY", default=20)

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

# Redacts Restaurant.dashboard_token out of connection/request logs. It rides
# in the WebSocket URL (browsers can't set custom headers on the WS
# handshake) — HTTP endpoints instead take it via Authorization header,
# which isn't logged by Daphne/Django's dev server by default.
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
