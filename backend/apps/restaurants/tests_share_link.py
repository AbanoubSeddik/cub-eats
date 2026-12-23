"""Restaurant share-link slug tests (see CLAUDE.md's "Restaurant share link").

Run with `python manage.py test` — needs the dev Postgres (Django creates a
throwaway `test_<db>` database) but not Redis/Twilio/Stripe.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from .models import Restaurant
from .slugs import FALLBACK_SLUG, unique_slug


class SlugGenerationTests(TestCase):
    def test_generated_from_name_on_create(self):
        r = Restaurant.objects.create(name="Campus Kebab House")
        self.assertEqual(r.slug, "campus-kebab-house")

    def test_punctuation_and_umlauts_are_ascii_folded(self):
        r = Restaurant.objects.create(name="Bremer Grill & Döner!")
        self.assertEqual(r.slug, "bremer-grill-doner")

    def test_names_that_slugify_identically_get_suffixes(self):
        a = Restaurant.objects.create(name="Pizza Co.")
        b = Restaurant.objects.create(name="Pizza Co!")
        c = Restaurant.objects.create(name="PIZZA co")
        self.assertEqual([a.slug, b.slug, c.slug], ["pizza-co", "pizza-co-2", "pizza-co-3"])

    def test_non_latin_name_falls_back(self):
        a = Restaurant.objects.create(name="مطعم")
        b = Restaurant.objects.create(name="مطعم الشام")
        self.assertEqual(a.slug, FALLBACK_SLUG)
        self.assertEqual(b.slug, f"{FALLBACK_SLUG}-2")

    def test_explicit_slug_is_kept(self):
        r = Restaurant.objects.create(name="Wok This Way", slug="wok")
        self.assertEqual(r.slug, "wok")

    def test_rename_does_not_change_slug(self):
        # Links already pasted into WhatsApp groups must keep resolving.
        r = Restaurant.objects.create(name="Old Name")
        r.name = "New Name"
        r.save()
        r.refresh_from_db()
        self.assertEqual(r.slug, "old-name")

    def test_resaving_does_not_collide_with_itself(self):
        r = Restaurant.objects.create(name="Solo")
        r.slug = ""
        r.save()
        self.assertEqual(r.slug, "solo")

    def test_unique_slug_helper(self):
        self.assertEqual(unique_slug("Bella Burger", set()), "bella-burger")
        self.assertEqual(unique_slug("Bella Burger", {"bella-burger", "bella-burger-2"}), "bella-burger-3")
        self.assertEqual(unique_slug("", set()), FALLBACK_SLUG)


class RestaurantBySlugApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.open = Restaurant.objects.create(name="Wok This Way")
        self.closed = Restaurant.objects.create(name="Green Bowl Co.", is_active=False)

    def test_lookup_returns_public_fields_only(self):
        res = self.client.get("/api/restaurants/by-slug/wok-this-way/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json(), {"id": self.open.id, "name": "Wok This Way", "description": "", "image_url": None, "is_active": True, "accepts_online_payment": False, "slug": "wok-this-way"}
        )
        self.assertNotIn("dashboard_token", res.json())
        self.assertNotIn("stripe_account_id", res.json())

    def test_lookup_is_case_insensitive(self):
        res = self.client.get("/api/restaurants/by-slug/Wok-This-Way/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["id"], self.open.id)

    def test_closed_restaurant_still_resolves(self):
        res = self.client.get("/api/restaurants/by-slug/green-bowl-co/")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["is_active"])

    def test_unknown_slug_is_404(self):
        self.assertEqual(self.client.get("/api/restaurants/by-slug/nope/").status_code, 404)

    def test_read_only(self):
        self.assertEqual(self.client.post("/api/restaurants/by-slug/wok-this-way/", {}).status_code, 405)
        self.assertEqual(self.client.delete("/api/restaurants/by-slug/wok-this-way/").status_code, 405)


@override_settings(STUDENT_APP_BASE_URL="https://eats.example.org")
class DashboardShareUrlTests(TestCase):
    def test_whoami_exposes_share_url(self):
        r = Restaurant.objects.create(name="Bella Burger")
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.dashboard_token}")
        res = client.get("/api/dashboard/me/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["slug"], "bella-burger")
        self.assertEqual(res.json()["share_url"], "https://eats.example.org/r/bella-burger?ref=wa")

    def test_whoami_requires_token(self):
        self.assertIn(APIClient().get("/api/dashboard/me/").status_code, (401, 403))


class SlugBackfillMigrationTests(TransactionTestCase):
    """Runs the real 0010 → 0011 → 0012 migrations against rows that
    existed before the slug column did."""

    before = [("restaurants", "0009_restaurant_alert_phone")]
    after = [("restaurants", "0012_restaurant_slug_unique")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old_apps = executor.loader.project_state(self.before).apps
        OldRestaurant = old_apps.get_model("restaurants", "Restaurant")
        self.ids = [
            OldRestaurant.objects.create(name=name).id for name in ["Pizza Co.", "Pizza Co!", "Bremen Pizza Co.", "مطعم"]
        ]

    def tearDown(self):
        # Leave the schema at the latest state for any test that follows.
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_backfill_assigns_unique_slugs_in_pk_order(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.after)
        new_apps = executor.loader.project_state(self.after).apps
        Restaurant_ = new_apps.get_model("restaurants", "Restaurant")
        slugs = [Restaurant_.objects.get(id=i).slug for i in self.ids]
        self.assertEqual(slugs, ["pizza-co", "pizza-co-2", "bremen-pizza-co", FALLBACK_SLUG])
