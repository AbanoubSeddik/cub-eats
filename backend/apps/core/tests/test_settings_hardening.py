"""H5 — production settings: the production-config system check, the
DEBUG=False security flags, and `check --deploy` against a prod-like env."""

import os
import subprocess
import sys
from pathlib import Path

import environ
from django.test import SimpleTestCase, TestCase, override_settings

from apps.core.checks import check_production_config, check_production_config_deploy, production_config_errors
from config.security import production_security_settings

BACKEND_DIR = Path(__file__).resolve().parents[3]

STRONG_KEY = "k" + "x7Qp2Lm9Zr4Tv8Wy1Bn6Hc3Js5Df0Ga" * 3

GOOD_PROD = dict(
    DEBUG_CONFIGURED=False,
    SECRET_KEY=STRONG_KEY,
    ALLOWED_HOSTS=["api.cubeats.example"],
    STRIPE_SECRET_KEY="sk_live_realistic_value",
    STRIPE_PUBLISHABLE_KEY="pk_live_realistic_value",
    STRIPE_WEBHOOK_SECRET="whsec_realistic_value",
    TWILIO_ACCOUNT_SID="AC0123456789abcdef",
    TWILIO_AUTH_TOKEN="realistic-token",
    TWILIO_VERIFY_SERVICE_SID="VA0123456789abcdef",
    VAPID_PRIVATE_KEY="realistic-private",
    VAPID_PUBLIC_KEY="realistic-public",
    CORS_ALLOWED_ORIGINS=["https://eats.example", "https://dashboard.eats.example", "capacitor://localhost", "https://localhost"],
    STUDENT_APP_BASE_URL="https://eats.example",
    DASHBOARD_APP_BASE_URL="https://dashboard.eats.example",
    DRIVER_APP_BASE_URL="https://driver.eats.example",
    WS_ALLOWED_ORIGINS=["https://eats.example", "https://dashboard.eats.example", "capacitor://localhost", "https://localhost"],
    ADMIN_URL="ops-4f9a1c/",
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    TRUSTED_PROXY_COUNT=1,
)


def ids(messages):
    return {m.id for m in messages}


class ProductionConfigCheckTests(SimpleTestCase):
    def test_good_production_config_passes(self):
        with override_settings(**GOOD_PROD):
            self.assertEqual(production_config_errors(), [])
            self.assertEqual(check_production_config(None), [])

    def test_silent_when_debug_configured(self):
        with override_settings(**{**GOOD_PROD, "DEBUG_CONFIGURED": True, "SECRET_KEY": "dev-secret-key-change-me"}):
            self.assertEqual(check_production_config(None), [])
            # ...but `check --deploy` still reports it.
            self.assertIn("cubeats.E001", ids(check_production_config_deploy(None)))

    def test_deploy_twin_does_not_double_report(self):
        with override_settings(**{**GOOD_PROD, "SECRET_KEY": "short"}):
            self.assertEqual(check_production_config_deploy(None), [])
            self.assertIn("cubeats.E001", ids(check_production_config(None)))

    def assertFires(self, code, **overrides):
        with override_settings(**{**GOOD_PROD, **overrides}):
            found = ids(check_production_config(None))
        self.assertIn(code, found, overrides)

    def test_weak_secret_keys(self):
        for key in ("dev-secret-key-change-me", "django-insecure-" + "a1b2c3d4e5" * 6, "short", "a" * 80):
            self.assertFires("cubeats.E001", SECRET_KEY=key)

    def test_allowed_hosts_wildcard(self):
        self.assertFires("cubeats.E002", ALLOWED_HOSTS=["*"])
        self.assertFires("cubeats.E002", ALLOWED_HOSTS=[])
        self.assertFires("cubeats.W003", ALLOWED_HOSTS=["api.cubeats.example", "localhost"])

    def test_placeholder_credentials(self):
        self.assertFires("cubeats.E004", STRIPE_SECRET_KEY="sk_test_placeholder")
        self.assertFires("cubeats.E004", STRIPE_PUBLISHABLE_KEY="")
        self.assertFires("cubeats.E005", STRIPE_WEBHOOK_SECRET="whsec_placeholder")
        self.assertFires("cubeats.W006", STRIPE_SECRET_KEY="sk_test_realistic")
        self.assertFires("cubeats.E007", TWILIO_ACCOUNT_SID="ACplaceholder")
        self.assertFires("cubeats.E007", TWILIO_AUTH_TOKEN="placeholder")
        self.assertFires("cubeats.E008", VAPID_PRIVATE_KEY="")

    def test_cors_origins(self):
        for origin in ("http://localhost:5173", "http://eats.example", "https://127.0.0.1:5174", "http://localhost"):
            self.assertFires("cubeats.E009", CORS_ALLOWED_ORIGINS=["https://eats.example", origin])

    def test_public_urls(self):
        self.assertFires("cubeats.E010", STUDENT_APP_BASE_URL="http://localhost:5173")
        self.assertFires("cubeats.E010", STUDENT_APP_BASE_URL="http://eats.example")
        self.assertFires("cubeats.E013", DASHBOARD_APP_BASE_URL="http://localhost:5174")
        self.assertFires("cubeats.E015", DRIVER_APP_BASE_URL="http://localhost:5175")
        self.assertFires("cubeats.E015", DRIVER_APP_BASE_URL="http://driver.eats.example")

    def test_ws_origins(self):
        for origin in ("http://localhost:5174", "http://eats.example", "http://localhost"):
            self.assertFires("cubeats.E014", WS_ALLOWED_ORIGINS=["https://eats.example", origin])

    def test_default_admin_url(self):
        self.assertFires("cubeats.E011", ADMIN_URL="admin/")

    def test_proxy_header_without_proxy_count(self):
        self.assertFires("cubeats.W012", TRUSTED_PROXY_COUNT=0)


class ProductionSecurityFlagsTests(TestCase):
    """The values settings.py applies when DEBUG is False."""

    def prod_flags(self, **env_vars):
        with mock_env(env_vars):
            return production_security_settings(environ.Env())

    def test_defaults(self):
        flags = self.prod_flags()
        self.assertTrue(flags["SECURE_SSL_REDIRECT"])
        self.assertEqual(flags["SECURE_HSTS_SECONDS"], 3600)
        self.assertTrue(flags["SESSION_COOKIE_SECURE"])
        self.assertTrue(flags["CSRF_COOKIE_SECURE"])
        self.assertTrue(flags["SECURE_CONTENT_TYPE_NOSNIFF"])
        self.assertEqual(flags["X_FRAME_OPTIONS"], "DENY")
        self.assertEqual(flags["SECURE_REFERRER_POLICY"], "same-origin")
        self.assertIsNone(flags["SECURE_PROXY_SSL_HEADER"])  # env-gated, off unless asked for

    def test_env_overrides(self):
        flags = self.prod_flags(
            DJANGO_SECURE_PROXY_SSL_HEADER="True", DJANGO_SECURE_HSTS_SECONDS="31536000",
            DJANGO_CSRF_TRUSTED_ORIGINS="https://ops.eats.example",
        )
        self.assertEqual(flags["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(flags["SECURE_HSTS_SECONDS"], 31536000)
        self.assertEqual(flags["CSRF_TRUSTED_ORIGINS"], ["https://ops.eats.example"])

    def test_headers_on_real_responses(self):
        flags = self.prod_flags(DJANGO_SECURE_PROXY_SSL_HEADER="True")
        with override_settings(DEBUG=False, **flags):
            # Plain HTTP -> redirected to HTTPS...
            response = self.client.get("/api/colleges/")
            self.assertEqual(response.status_code, 301)
            self.assertTrue(response["Location"].startswith("https://"))
            # ...except the LB health probe.
            self.assertEqual(self.client.get("/api/health/").status_code, 200)
            # Over HTTPS (as reported by the trusted proxy): HSTS + headers.
            response = self.client.get("/api/colleges/", headers={"x-forwarded-proto": "https"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Strict-Transport-Security"], "max-age=3600")
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response["X-Frame-Options"], "DENY")
            self.assertEqual(response["Referrer-Policy"], "same-origin")

    def test_debug_false_404_does_not_leak_urlconf(self):
        with override_settings(DEBUG=False):
            response = self.client.get("/definitely-not-a-route/")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"api/", response.content)
        self.assertNotIn(b"URLconf", response.content)


class mock_env:
    """Temporarily set os.environ keys (django-environ reads os.environ)."""

    KEYS = (
        "DJANGO_SECURE_PROXY_SSL_HEADER", "DJANGO_SECURE_SSL_REDIRECT", "DJANGO_SECURE_HSTS_SECONDS",
        "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", "DJANGO_SECURE_HSTS_PRELOAD", "DJANGO_CSRF_TRUSTED_ORIGINS",
    )

    def __init__(self, values):
        self.values = values

    def __enter__(self):
        self.saved = {k: os.environ.pop(k, None) for k in self.KEYS}
        os.environ.update(self.values)

    def __exit__(self, *exc):
        for k in self.KEYS:
            os.environ.pop(k, None)
            if self.saved[k] is not None:
                os.environ[k] = self.saved[k]


def prod_like_env():
    """A complete production-like environment for a subprocess (every
    variable settings.py reads that matters, so the developer's .env —
    which django-environ only uses for keys NOT already set — can't leak
    dev values in)."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR", "SYSTEMROOT")}
    env.update(
        DJANGO_SETTINGS_MODULE="config.settings",
        DJANGO_DEBUG="False",
        DJANGO_SECRET_KEY=STRONG_KEY,
        DJANGO_ALLOWED_HOSTS="api.cubeats.example",
        DJANGO_ADMIN_URL="ops-4f9a1c/",
        DJANGO_SECURE_PROXY_SSL_HEADER="True",
        TRUSTED_PROXY_COUNT="1",
        CORS_ALLOWED_ORIGINS="https://eats.example,https://dashboard.eats.example,capacitor://localhost,https://localhost",
        STUDENT_APP_BASE_URL="https://eats.example",
        DASHBOARD_APP_BASE_URL="https://dashboard.eats.example",
        DRIVER_APP_BASE_URL="https://driver.eats.example",
        STRIPE_SECRET_KEY="sk_live_realistic_value",
        STRIPE_PUBLISHABLE_KEY="pk_live_realistic_value",
        STRIPE_WEBHOOK_SECRET="whsec_realistic_value",
        STRIPE_CONNECT_WEBHOOK_SECRET="whsec_realistic_connect",
        TWILIO_ACCOUNT_SID="AC0123456789abcdef",
        TWILIO_AUTH_TOKEN="realistic-token",
        TWILIO_VERIFY_SERVICE_SID="VA0123456789abcdef",
        TWILIO_SMS_FROM="+4915100000000",
        VAPID_PRIVATE_KEY="realistic-private",
        VAPID_PUBLIC_KEY="realistic-public",
        DATABASE_URL=os.environ.get("DATABASE_URL", "postgres://cubeats:cubeats_dev_password@127.0.0.1:5432/cubeats"),
        REDIS_URL=os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"),
        CACHE_URL=os.environ.get("CACHE_URL", "redis://127.0.0.1:6379/1"),
    )
    return env


class ManagePyCheckSubprocessTests(SimpleTestCase):
    """Real `manage.py check` runs in a fresh interpreter, so settings.py is
    evaluated with DEBUG genuinely off."""

    def run_manage(self, *args, env):
        return subprocess.run(
            [sys.executable, "manage.py", *args], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120,
        )

    def test_check_deploy_passes_with_prod_like_env(self):
        result = self.run_manage("check", "--deploy", "--fail-level", "ERROR", env=prod_like_env())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Remaining warnings are the documented, deliberate HSTS ramp ones
        # (W005 includeSubDomains, W021 preload) + test-mode-free config.
        for code in ("security.W004", "security.W008", "security.W009", "security.W012", "security.W016", "security.W018", "security.W020"):
            self.assertNotIn(code, result.stdout + result.stderr)

    def test_bad_prod_config_refuses_to_start(self):
        env = prod_like_env()
        env.update(DJANGO_SECRET_KEY="dev-secret-key-change-me", DJANGO_ADMIN_URL="admin/", STRIPE_SECRET_KEY="sk_test_placeholder")
        result = self.run_manage("check", env=env)
        self.assertNotEqual(result.returncode, 0)
        for code in ("cubeats.E001", "cubeats.E004", "cubeats.E011"):
            self.assertIn(code, result.stderr)

    def test_missing_secret_key_fails_fast(self):
        env = prod_like_env()
        env["DJANGO_SECRET_KEY"] = ""
        result = self.run_manage("check", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY is not set", result.stderr)
