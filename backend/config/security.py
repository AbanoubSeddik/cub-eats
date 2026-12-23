"""HTTPS / cookie / header hardening applied when DEBUG is False.

A function (not inline in settings.py) so the exact production values are
importable by tests — settings.py itself is only evaluated once, with the
developer's DEBUG=True, so `override_settings(**production_security_settings(env))`
is how the test suite exercises the real production configuration.

Every knob that depends on the hosting setup is env-driven; the defaults
are the safe choice for "Django behind one TLS-terminating reverse proxy".
"""


def production_security_settings(env):
    behind_tls_proxy = env.bool("DJANGO_SECURE_PROXY_SSL_HEADER", default=False)
    return {
        # Only trust X-Forwarded-Proto when a proxy we control sets it (and
        # strips any client-supplied copy). Enabling this without such a
        # proxy would let a client claim HTTPS; leaving it off behind one
        # makes SECURE_SSL_REDIRECT loop forever (Django only ever sees the
        # proxy's plain-HTTP hop).
        "SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https") if behind_tls_proxy else None,
        "SECURE_SSL_REDIRECT": env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True),
        # Load-balancer health probes usually speak plain HTTP to the
        # backend; a 301 would mark every instance unhealthy.
        "SECURE_REDIRECT_EXEMPT": [r"^api/health/$"],
        # HSTS ramp: start at 1 hour (3600) so a TLS misconfiguration is
        # recoverable within the hour. Once HTTPS has been solid for a while,
        # raise DJANGO_SECURE_HSTS_SECONDS stepwise (1 day -> 1 week -> 1 year
        # = 31536000), then — only if EVERY subdomain serves HTTPS — set
        # DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS=True and finally
        # DJANGO_SECURE_HSTS_PRELOAD=True and submit to hstspreload.org.
        # Preload is effectively irreversible (months to get removed).
        "SECURE_HSTS_SECONDS": env.int("DJANGO_SECURE_HSTS_SECONDS", default=3600),
        "SECURE_HSTS_INCLUDE_SUBDOMAINS": env.bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False),
        "SECURE_HSTS_PRELOAD": env.bool("DJANGO_SECURE_HSTS_PRELOAD", default=False),
        # Only Django admin uses cookies (session + CSRF); the APIs are
        # bearer-token only. Both cookies HTTPS-only in production.
        "SESSION_COOKIE_SECURE": True,
        "CSRF_COOKIE_SECURE": True,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        # Needed only if the admin is reached through an origin other than
        # the API host itself (e.g. a separate admin domain), comma-separated
        # full origins: https://ops.example.org
        "CSRF_TRUSTED_ORIGINS": env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[]),
        "SECURE_REFERRER_POLICY": "same-origin",
        "SECURE_CONTENT_TYPE_NOSNIFF": True,
        "SECURE_CROSS_ORIGIN_OPENER_POLICY": "same-origin",
        "X_FRAME_OPTIONS": "DENY",
    }
