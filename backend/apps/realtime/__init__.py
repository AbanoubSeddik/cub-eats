"""WebSocket authentication: short-lived single-use tickets, origin
checking, credential revocation. See CLAUDE.md "Security hardening: tokens &
realtime". Not a Django app (no models) — just a package, so it needs no
INSTALLED_APPS entry; its URLs are included from config/urls.py."""
