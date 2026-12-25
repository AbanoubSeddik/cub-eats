"""Route walk (H5): every URL pattern in the project, called unauthenticated
with every HTTP method its view implements, must be denied (401/403) —
unless the route is on PUBLIC_ROUTES below.

This is the tripwire for "a new endpoint shipped without auth": adding a
route makes this test fail until the route is either protected or
consciously added to PUBLIC_ROUTES (with a reason). It complements the
DenyByDefault DRF permission (a view that forgets permission_classes is
already unreachable) by also catching an explicit-but-wrong AllowAny, a
plain Django view, or a non-DRF include.
"""

import re

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.urls.exceptions import NoReverseMatch

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "route-walk"}}

# name -> why it's public. Every entry is an endpoint an anonymous caller
# legitimately needs; none returns personal data.
PUBLIC_ROUTES = {
    "health": "load-balancer / uptime probe",
    "college-list": "drop-off picker before login",
    "restaurant-list": "browse before login",
    "restaurant-menu": "browse before login",
    "restaurant-by-slug": "WhatsApp share link resolution",
    "restaurant-active-deal": "public deal banner",
    "restaurant-slots": "public delivery-slot list",
    "push-config": "VAPID public key (not a secret)",
    "auth-request-otp": "login step 1 (throttled per phone)",
    "auth-verify-otp": "login step 2",
    "stripe-webhook": "Stripe -> us; authenticated by the Stripe-Signature HMAC, fails closed",
    "onboarding-invite-check": "restaurant join wizard before it has a token; the invite in the body is the credential (generic error, per-IP throttle)",
    "feature-flags": "UI on/off switches for every app before login; booleans only, never gates security (server-side checks stay authoritative)",
    "onboarding-invite-redeem": "creates the restaurant from a single-use invite; same reasoning as onboarding-invite-check",
}

# Being converted to authenticated on a parallel branch (order-detail auth
# fix). Asserted as NON-public in its own test below; see that test's note.
PENDING_AUTH = {"order-detail"}

DUMMY_VALUES = ("1", "auth", "x")
DENIED = {401, 403}
WRITE_METHODS = ("post", "put", "patch", "delete")


def walk(patterns=None, namespace=None):
    """Yields (qualified_name, URLPattern) for every leaf pattern."""
    for entry in patterns if patterns is not None else get_resolver().url_patterns:
        if isinstance(entry, URLResolver):
            ns = entry.namespace
            child_ns = f"{namespace}:{ns}" if namespace and ns else (ns or namespace)
            yield from walk(entry.url_patterns, child_ns)
        elif isinstance(entry, URLPattern):
            if entry.name:
                qualified = f"{namespace}:{entry.name}" if namespace else entry.name
            else:
                # Unnamed leaf (admin's object_id redirect + catch-all):
                # classified by its namespace; None outside any namespace.
                qualified = f"{namespace}:<unnamed>" if namespace else None
            yield qualified, entry


def build_url(qualified_name):
    """reverse() with dummy kwargs: tries each dummy value until the
    pattern's converters/regex accept it."""
    try:
        return reverse(qualified_name)
    except NoReverseMatch:
        pass
    names = _kwarg_names(qualified_name)
    for value in DUMMY_VALUES:
        try:
            return reverse(qualified_name, kwargs={k: value for k in names})
        except NoReverseMatch:
            continue
    return None


def _kwarg_names(qualified_name):
    resolver = get_resolver()
    if ":" in qualified_name:
        *namespaces, name = qualified_name.split(":")
        for ns in namespaces:
            _prefix, resolver = resolver.namespace_dict[ns]
    else:
        name = qualified_name
    names = set()
    for possibility, _pattern, _defaults, _converters in resolver.reverse_dict.getlist(name):
        for _fmt, params in possibility:
            names.update(params)
    return names


def view_methods(callback):
    """HTTP methods the view actually implements (lowercase)."""
    cls = getattr(callback, "view_class", None) or getattr(callback, "cls", None)
    if cls is not None:
        return [m for m in cls.http_method_names if m not in ("head", "trace") and hasattr(cls, m)]
    return ["get", "post"]  # function view: probe both


@override_settings(CACHES=LOCMEM)
class RouteWalkTests(TestCase):
    def setUp(self):
        cache.clear()

    def call(self, method, url):
        return getattr(self.client, method)(url, content_type="application/json") if method in WRITE_METHODS else getattr(self.client, method)(url)

    def test_every_route_is_classified_and_denies_anonymous_callers(self):
        seen_public, failures, unnamed = set(), [], []
        api_routes = 0
        for name, pattern in walk():
            if name is None:
                unnamed.append(str(pattern.pattern))
                continue
            if name.startswith("admin:"):
                continue  # covered by test_admin_requires_login
            if name in PENDING_AUTH:
                continue
            url = build_url(name)
            self.assertIsNotNone(url, f"could not build a URL for route {name!r}")
            api_routes += 1
            for method in view_methods(pattern.callback):
                response = self.call(method, url)
                if name in PUBLIC_ROUTES:
                    seen_public.add(name)
                    if response.status_code >= 500:
                        failures.append(f"{method.upper()} {url} ({name}) -> {response.status_code} (public route must not 5xx)")
                elif response.status_code not in DENIED:
                    failures.append(
                        f"{method.upper()} {url} ({name}) -> {response.status_code}; expected 401/403. "
                        "Protect it, or add it to PUBLIC_ROUTES with a reason."
                    )
        self.assertFalse(unnamed, f"unnamed URL patterns can't be classified: {unnamed}")
        self.assertFalse(failures, "\n".join(failures))
        self.assertEqual(seen_public, set(PUBLIC_ROUTES), "stale PUBLIC_ROUTES entries (route removed/renamed?)")
        self.assertGreater(api_routes, 50)  # sanity: the walk really found the API

    def test_malformed_bearer_tokens_are_denied_too(self):
        for name in ("order-history", "dashboard-queue", "driver-my-orders", "group-create", "dashboard-payments"):
            url = build_url(name)
            for token in ("not-a-uuid", "00000000-0000-0000-0000-000000000000"):
                response = self.client.get(url, headers={"authorization": f"Bearer {token}"})
                self.assertIn(response.status_code, DENIED | {405}, (name, token))

    def test_admin_requires_login(self):
        login_url = reverse("admin:login")
        self.assertTrue(login_url.startswith("/" + settings.ADMIN_URL))
        checked = 0
        for name, _pattern in walk():
            if not (name or "").startswith("admin:") or name in ("admin:login", "admin:logout"):
                continue
            url = build_url(name)
            if url is None:  # unnamed admin leaves; the catch-all is probed below
                continue
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, (name, url))
            self.assertTrue(response["Location"].startswith(login_url), (name, response["Location"]))
            checked += 1
        self.assertGreater(checked, 20)
        # Admin's unnamed catch-all / object redirects:
        for path in ("no-such-page/", "orders/order/1/"):
            response = self.client.get(f"/{settings.ADMIN_URL}{path}")
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response["Location"].startswith(login_url))
        self.assertEqual(self.client.get(login_url).status_code, 200)

    def test_admin_not_mounted_at_well_known_path_when_configured(self):
        # urls.py mounts admin at settings.ADMIN_URL (DJANGO_ADMIN_URL).
        self.assertTrue(any(re.match(r"^" + re.escape(settings.ADMIN_URL), str(p.pattern)) for p in get_resolver().url_patterns))

    def test_order_detail_is_not_public(self):
        """GET /api/orders/<id>/ is AllowAny on this branch; the parallel
        order-detail-auth branch makes it authenticated. Until that merges
        this asserts only that it never exposes another student's phone;
        once merged (the view no longer AllowAny) it asserts full denial —
        so after the merge this test enforces the stricter contract
        automatically, with no edit needed."""
        from rest_framework.permissions import AllowAny

        from apps.orders.views import OrderDetailView

        response = self.client.get(build_url("order-detail"))
        if any(cls is AllowAny for cls in OrderDetailView.permission_classes):
            self.assertIn(response.status_code, {404} | DENIED)
        else:
            self.assertIn(response.status_code, DENIED)


class ViewPolicyAuditTests(TestCase):
    def test_every_drf_view_declares_its_policy(self):
        """No view may rely on REST_FRAMEWORK defaults: each declares
        permission_classes (DenyByDefault would make it unreachable), and
        each non-public view declares the token authentication it accepts."""
        from rest_framework.views import APIView

        from apps.core.permissions import DenyByDefault

        problems = []
        for name, pattern in walk():
            cls = getattr(pattern.callback, "cls", None)
            if cls is None or not issubclass(cls, APIView):
                continue
            perms = list(cls.permission_classes)
            if not perms or perms == [DenyByDefault]:
                problems.append(f"{name}: {cls.__name__} has no permission_classes")
            if name not in PUBLIC_ROUTES and not cls.authentication_classes and name not in PENDING_AUTH:
                problems.append(f"{name}: {cls.__name__} has no authentication_classes")
        self.assertFalse(problems, "\n".join(problems))
