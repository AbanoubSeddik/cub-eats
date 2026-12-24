"""Production-configuration system checks (fail fast on an unsafe deploy).

Registered as normal (non-deploy) checks, so a production process started
with DJANGO_DEBUG=False refuses to boot — runserver, migrate, and every
other management command run system checks first — instead of quietly
serving with a dev secret key, placeholder Stripe/Twilio credentials, or
localhost CORS origins.

Why `settings.DEBUG_CONFIGURED` and not `settings.DEBUG`: Django's test
runner forces settings.DEBUG = False *before* running system checks, so a
check keyed on DEBUG would fire on every developer's `manage.py test`.
DEBUG_CONFIGURED is the env-derived value captured when settings.py
loaded, i.e. what the operator actually asked for.

`manage.py check --deploy` additionally runs them regardless of DEBUG (the
deploy-tagged twin below), so the check can be exercised against a
prod-like env from a dev machine.
"""

from urllib.parse import urlparse

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

# Known-weak values that have shipped in this repo's own examples/defaults.
WEAK_SECRET_KEYS = {
    "dev-secret-key-change-me",
    "change-me",
    "changeme",
    "secret",
    "dev-only-insecure-secret-key-do-not-use-in-production",
}
MIN_SECRET_KEY_LENGTH = 50
MIN_SECRET_KEY_UNIQUE_CHARS = 5  # same threshold Django's own security.W009 uses

# Native-shell WebView origins of the Capacitor student app (Capacitor 8:
# iOS serves the bundle from capacitor://localhost, Android from
# https://localhost). They are "localhost" by construction, but no remote
# website can send them, so they're legitimate production CORS origins —
# the only localhost-ish values allowed.
NATIVE_APP_ORIGINS = {"capacitor://localhost", "https://localhost"}

LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]", "10.0.2.2"}


def _is_placeholder(value):
    value = (value or "").strip()
    return not value or "placeholder" in value.lower() or value.lower() in {"changeme", "change-me", "todo", "xxx"}


def _is_local_url(url):
    host = (urlparse(url).hostname or "").lower()
    return host in LOCAL_HOSTNAMES or host.endswith(".localhost")


def production_config_errors():
    """Every reason the current settings are unsafe to run with
    DEBUG=False. Pure function of django.conf.settings (tests call it under
    override_settings)."""
    problems = []

    def error(msg, hint, code):
        problems.append(Error(msg, hint=hint, id=f"cubeats.E{code:03d}"))

    def warning(msg, hint, code):
        problems.append(Warning(msg, hint=hint, id=f"cubeats.W{code:03d}"))

    key = settings.SECRET_KEY or ""
    if (
        key in WEAK_SECRET_KEYS
        or key.startswith("django-insecure-")
        or "change-me" in key.lower()
        or len(key) < MIN_SECRET_KEY_LENGTH
        or len(set(key)) < MIN_SECRET_KEY_UNIQUE_CHARS
    ):
        error(
            "DJANGO_SECRET_KEY is a default, example, or weak value.",
            f"Generate one with `python -c \"import secrets; print(secrets.token_urlsafe(64))\"` "
            f"(>= {MIN_SECRET_KEY_LENGTH} chars) and keep it in the host's secret store.",
            1,
        )

    hosts = list(settings.ALLOWED_HOSTS)
    if not hosts or "*" in hosts:
        error("DJANGO_ALLOWED_HOSTS is empty or contains '*'.", "List the real API hostname(s) only.", 2)
    elif any(h.lower() in LOCAL_HOSTNAMES for h in hosts):
        warning(
            "DJANGO_ALLOWED_HOSTS still contains a localhost/emulator entry.",
            "Harmless but unnecessary in production — remove localhost/127.0.0.1/10.0.2.2.",
            3,
        )

    for name in ("STRIPE_SECRET_KEY", "STRIPE_PUBLISHABLE_KEY"):
        if _is_placeholder(getattr(settings, name, "")):
            error(f"{name} is empty or a placeholder.", "Set the real Stripe key for this environment.", 4)
    webhook_secret = getattr(settings, "STRIPE_WEBHOOK_SECRET", "")
    if webhook_secret and _is_placeholder(webhook_secret):
        error("STRIPE_WEBHOOK_SECRET is a placeholder.", "Set the real whsec_... value, or leave it empty if no webhook is configured.", 5)
    if (getattr(settings, "STRIPE_SECRET_KEY", "") or "").startswith("sk_test_"):
        warning(
            "STRIPE_SECRET_KEY is a test-mode key.",
            "Fine for a closed pilot on test mode; switch to sk_live_ before taking real payments.",
            6,
        )

    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_VERIFY_SERVICE_SID"):
        if _is_placeholder(getattr(settings, name, "")):
            error(f"{name} is empty or a placeholder.", "Student login (SMS OTP) cannot work without real Twilio credentials.", 7)

    for name in ("VAPID_PRIVATE_KEY", "VAPID_PUBLIC_KEY"):
        if _is_placeholder(getattr(settings, name, "")):
            error(f"{name} is empty or a placeholder.", "Generate a VAPID key pair (command in .env.example).", 8)

    bad_origins = [
        origin for origin in settings.CORS_ALLOWED_ORIGINS
        if origin not in NATIVE_APP_ORIGINS and (origin.startswith("http://") or _is_local_url(origin))
    ]
    if bad_origins:
        error(
            f"CORS_ALLOWED_ORIGINS contains localhost or plain-http origins: {', '.join(bad_origins)}.",
            "Only the deployed https:// frontend origins (plus capacitor://localhost and https://localhost "
            "for the native student app) belong here.",
            9,
        )

    student_url = getattr(settings, "STUDENT_APP_BASE_URL", "")
    if not student_url.startswith("https://") or _is_local_url(student_url):
        error(
            "STUDENT_APP_BASE_URL is not a public https:// URL.",
            "Restaurants share <STUDENT_APP_BASE_URL>/r/<slug> in WhatsApp — it must be the real student-app domain.",
            10,
        )
    dashboard_url = getattr(settings, "DASHBOARD_APP_BASE_URL", None)
    if dashboard_url is not None and (not dashboard_url.startswith("https://") or _is_local_url(dashboard_url)):
        error(
            "DASHBOARD_APP_BASE_URL is not a public https:// URL.",
            "Stripe Connect onboarding returns restaurants to this origin.",
            13,
        )

    bad_ws_origins = [
        origin for origin in getattr(settings, "WS_ALLOWED_ORIGINS", [])
        if origin not in NATIVE_APP_ORIGINS and (origin.startswith("http://") or _is_local_url(origin))
    ]
    if bad_ws_origins:
        error(
            f"WS_ALLOWED_ORIGINS contains localhost or plain-http origins: {', '.join(bad_ws_origins)}.",
            "Set WS_ALLOWED_ORIGINS to the deployed https:// frontend origins plus capacitor://localhost "
            "and https://localhost (native student app). Its default copies the dev CORS list.",
            14,
        )
    driver_url = getattr(settings, "DRIVER_APP_BASE_URL", None)
    if driver_url is not None and (not driver_url.startswith("https://") or _is_local_url(driver_url)):
        error(
            "DRIVER_APP_BASE_URL is not a public https:// URL.",
            "Driver login links (<DRIVER_APP_BASE_URL>/login#t=...) carry a credential — they must point "
            "at the real driver-app domain over https.",
            15,
        )

    admin_url = getattr(settings, "ADMIN_URL", "admin/")
    if admin_url.strip("/") in {"admin", "django-admin", ""}:
        error(
            "ADMIN_URL is the well-known default.",
            "Set DJANGO_ADMIN_URL to a non-guessable path (e.g. `ops-<random>/`). It is not a security "
            "boundary on its own — see HANDOFF §9 for IP allowlisting/2FA — but it removes the admin "
            "login from drive-by scanners.",
            11,
        )

    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None) and not getattr(settings, "TRUSTED_PROXY_COUNT", 0):
        warning(
            "SECURE_PROXY_SSL_HEADER is set but TRUSTED_PROXY_COUNT is 0.",
            "Behind a reverse proxy, set TRUSTED_PROXY_COUNT (usually 1) so rate limits and admin "
            "lockouts key on the real client IP, not the proxy's.",
            12,
        )

    return problems


@register(Tags.security)
def check_production_config(app_configs, **kwargs):
    if getattr(settings, "DEBUG_CONFIGURED", settings.DEBUG):
        return []
    return production_config_errors()


@register(Tags.security, deploy=True)
def check_production_config_deploy(app_configs, **kwargs):
    # Under `check --deploy` with DEBUG off, the always-on check above
    # already reported everything — don't double-report.
    if not getattr(settings, "DEBUG_CONFIGURED", settings.DEBUG):
        return []
    return production_config_errors()
