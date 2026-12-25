"""Real menus: the bundled fixture files, the `import_menus` command and the
menu-structure fields (category / description / sort_order) on the public
and dashboard serializers. See CLAUDE.md "Real menus"."""

import json
import shutil
import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.onboarding.visibility import is_listed

from .menu_fixtures import (
    FIXTURE_DIR,
    MenuFixtureError,
    fixture_paths,
    load_menu_fixtures,
    parse_menu_fixture,
)
from .models import MenuItem, Restaurant

EXPECTED_SLUGS = {"delano", "hafen-kebab", "mafios-pizza-pasta", "mr-happy-burger", "ogalo"}


class BundledFixtureTests(SimpleTestCase):
    """Every committed menu file must load and be sane."""

    def test_all_five_restaurants_present(self):
        self.assertEqual({p.stem for p in fixture_paths()}, EXPECTED_SLUGS)

    def test_every_fixture_validates(self):
        fixtures = load_menu_fixtures()
        self.assertEqual(len(fixtures), 5)
        for fixture in fixtures:
            with self.subTest(fixture=fixture.slug):
                self.assertTrue(fixture.items)
                self.assertLessEqual(len(fixture.description), 200)

    def test_items_raw_file_checks(self):
        # Independent of the loader: read the JSON directly.
        for path in fixture_paths():
            data = json.loads(path.read_text(encoding="utf-8"))
            names = [item["name"] for item in data["items"]]
            with self.subTest(file=path.name):
                self.assertEqual(len(names), len(set(names)), "duplicate item names")
                for item in data["items"]:
                    self.assertTrue(item["name"].strip())
                    self.assertIsInstance(item["price"], str)
                    price = Decimal(item["price"])
                    self.assertGreater(price, 0, item["name"])
                    self.assertEqual(price, price.quantize(Decimal("0.01")), item["name"])
                    self.assertRegex(item["price"], r"^\d+\.\d{2}$", item["name"])


def _doc(**overrides):
    doc = {
        "slug": "test-grill",
        "name": "Test Grill",
        "description": "Grill",
        "items": [
            {"category": "Grill", "name": "Kebab", "price": "7.00", "description": "Meat"},
            {"category": "Drinks", "name": "Ayran", "price": "1.50"},
        ],
    }
    doc.update(overrides)
    return doc


class ValidatorTests(SimpleTestCase):
    def assertRejected(self, doc, fragment):
        with self.assertRaises(MenuFixtureError) as ctx:
            parse_menu_fixture(doc)
        self.assertIn(fragment, str(ctx.exception))

    def test_valid(self):
        fixture = parse_menu_fixture(_doc())
        self.assertEqual([i.sort_order for i in fixture.items], [1, 2])
        self.assertEqual(fixture.items[0].price, Decimal("7.00"))
        self.assertEqual(fixture.items[1].category, "Drinks")

    def test_bad_prices(self):
        for bad in ["0.00", "-1.00", "7", "7.5", "7,50", 7.5, "10000.00", "7.505"]:
            with self.subTest(price=bad):
                self.assertRejected(_doc(items=[{"name": "X", "price": bad}]), "price")

    def test_empty_or_duplicate_names(self):
        self.assertRejected(_doc(items=[{"name": "", "price": "1.00"}]), "empty")
        self.assertRejected(_doc(items=[{"name": "A", "price": "1.00"}, {"name": "A", "price": "2.00"}]), "duplicate")

    def test_slug_must_match_name(self):
        self.assertRejected(_doc(slug="other"), "does not match")

    def test_unknown_keys_rejected(self):
        self.assertRejected(_doc(items=[{"name": "A", "price": "1.00", "allergens": "x"}]), "unknown keys")
        self.assertRejected(_doc(owner="x"), "unknown keys")

    def test_long_restaurant_description_rejected(self):
        self.assertRejected(_doc(description="x" * 201), "longer than 200")


class ImportMenusCommandTests(TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.write(_doc())

    def write(self, doc):
        (self.dir / f"{doc['slug']}.json").write_text(json.dumps(doc), encoding="utf-8")

    def run_cmd(self, *args):
        out = StringIO()
        call_command("import_menus", "--dir", str(self.dir), *args, stdout=out)
        return out.getvalue()

    def test_creates_restaurant_and_items(self):
        output = self.run_cmd()
        restaurant = Restaurant.objects.get(slug="test-grill")
        self.assertEqual(restaurant.name, "Test Grill")
        self.assertEqual(restaurant.description, "Grill")
        self.assertFalse(restaurant.is_active)  # created closed
        self.assertTrue(restaurant.dashboard_token_hash)
        items = list(restaurant.menu_items.order_by("sort_order"))
        self.assertEqual([(i.name, i.price, i.category, i.sort_order) for i in items], [
            ("Kebab", Decimal("7.00"), "Grill", 1),
            ("Ayran", Decimal("1.50"), "Drinks", 2),
        ])
        self.assertEqual(items[0].description, "Meat")
        self.assertTrue(all(i.is_available and i.import_source == "test-grill" for i in items))
        self.assertIn("created 2", output)
        self.assertIn("issue_login_link --restaurant test-grill", output)

    def test_no_token_in_output(self):
        output = self.run_cmd()
        restaurant = Restaurant.objects.get(slug="test-grill")
        self.assertNotIn(restaurant.dashboard_token_hash, output)
        self.assertNotIn("login#t=", output)

    def test_created_restaurant_is_listed(self):
        # Founder/admin-created (no onboarding row) -> listed, shown closed.
        self.run_cmd()
        self.assertTrue(is_listed(Restaurant.objects.get(slug="test-grill")))

    def test_rerun_is_noop(self):
        self.run_cmd()
        before = list(MenuItem.objects.order_by("pk").values())
        restaurant_before = Restaurant.objects.values().get(slug="test-grill")
        output = self.run_cmd()
        self.assertEqual(list(MenuItem.objects.order_by("pk").values()), before)
        self.assertEqual(Restaurant.objects.values().get(slug="test-grill"), restaurant_before)
        self.assertEqual(Restaurant.objects.count(), 1)
        self.assertIn("Nothing to change.", output)

    def test_changed_price_updates(self):
        self.run_cmd()
        kebab = MenuItem.objects.get(name="Kebab")
        doc = _doc()
        doc["items"][0]["price"] = "7.50"
        self.write(doc)
        output = self.run_cmd()
        kebab.refresh_from_db()
        self.assertEqual(kebab.price, Decimal("7.50"))
        self.assertEqual(MenuItem.objects.count(), 2)
        self.assertIn("Kebab: price", output)

    def test_removed_item_marked_unavailable_not_deleted(self):
        self.run_cmd()
        self.write(_doc(items=[{"category": "Grill", "name": "Kebab", "price": "7.00", "description": "Meat"}]))
        output = self.run_cmd()
        ayran = MenuItem.objects.get(name="Ayran")
        self.assertFalse(ayran.is_available)
        self.assertTrue(MenuItem.objects.get(name="Kebab").is_available)
        self.assertIn("Ayran: no longer in the file", output)
        # And a further run doesn't report it again.
        self.assertIn("Nothing to change.", self.run_cmd())

    def test_hand_made_items_untouched(self):
        self.run_cmd()
        restaurant = Restaurant.objects.get(slug="test-grill")
        own = MenuItem.objects.create(restaurant=restaurant, name="Chef special", price=Decimal("9.00"))
        self.run_cmd()
        own.refresh_from_db()
        self.assertTrue(own.is_available)
        self.assertEqual(own.import_source, "")

    def test_availability_and_restaurant_state_kept_on_update(self):
        self.run_cmd()
        restaurant = Restaurant.objects.get(slug="test-grill")
        restaurant.is_active = True
        restaurant.description = "Edited by the restaurant"
        restaurant.save()
        MenuItem.objects.filter(name="Kebab").update(is_available=False)  # sold out
        doc = _doc(description="New text")
        doc["items"][0]["price"] = "8.00"
        self.write(doc)
        self.run_cmd()
        restaurant.refresh_from_db()
        kebab = MenuItem.objects.get(name="Kebab")
        self.assertTrue(restaurant.is_active)
        self.assertEqual(restaurant.description, "Edited by the restaurant")
        self.assertFalse(kebab.is_available)
        self.assertEqual(kebab.price, Decimal("8.00"))

    def test_existing_hand_made_item_with_same_name_is_adopted(self):
        restaurant = Restaurant.objects.create(name="Test Grill")
        MenuItem.objects.create(restaurant=restaurant, name="Kebab", price=Decimal("6.00"))
        self.run_cmd()
        self.assertEqual(MenuItem.objects.filter(name="Kebab").count(), 1)
        kebab = MenuItem.objects.get(name="Kebab")
        self.assertEqual((kebab.price, kebab.import_source), (Decimal("7.00"), "test-grill"))

    def test_dry_run_writes_nothing(self):
        output = self.run_cmd("--dry-run")
        self.assertIn("DRY RUN", output)
        self.assertIn("created 2", output)
        self.assertFalse(Restaurant.objects.exists())
        self.assertFalse(MenuItem.objects.exists())
        # Also on an existing restaurant with pending changes.
        self.run_cmd()
        doc = _doc()
        doc["items"][0]["price"] = "9.99"
        self.write(doc)
        self.run_cmd("--dry-run")
        self.assertEqual(MenuItem.objects.get(name="Kebab").price, Decimal("7.00"))

    def test_restaurant_filter(self):
        self.write(_doc(slug="other-place", name="Other Place"))
        self.run_cmd("--restaurant", "other-place")
        self.assertEqual(list(Restaurant.objects.values_list("slug", flat=True)), ["other-place"])
        with self.assertRaises(CommandError):
            self.run_cmd("--restaurant", "nope")

    def test_invalid_fixture_writes_nothing(self):
        self.write(_doc(slug="broken-place", name="Broken Place", items=[{"name": "A", "price": "0.00"}]))
        with self.assertRaises(CommandError):
            self.run_cmd()
        self.assertFalse(Restaurant.objects.exists())

    def test_name_clash_with_other_slug_is_an_error(self):
        Restaurant.objects.create(name="Test Grill", slug="custom-slug")
        with self.assertRaises(CommandError):
            self.run_cmd()
        self.assertEqual(MenuItem.objects.count(), 0)

    def test_bundled_fixtures_import(self):
        call_command("import_menus", stdout=StringIO())
        self.assertEqual(set(Restaurant.objects.values_list("slug", flat=True)), EXPECTED_SLUGS)
        total = sum(len(f.items) for f in load_menu_fixtures(FIXTURE_DIR))
        self.assertEqual(MenuItem.objects.count(), total)


class MenuStructureSerializerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.restaurant = Restaurant.objects.create(name="Serializer Place")
        cls.second = MenuItem.objects.create(
            restaurant=cls.restaurant, name="Fries", price=Decimal("3.00"), category="Sides", sort_order=2
        )
        cls.first = MenuItem.objects.create(
            restaurant=cls.restaurant, name="Burger", price=Decimal("8.00"), category="Burger",
            description="Beef · cheese", sort_order=1,
        )

    def dashboard(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.restaurant.dashboard_token}")
        return client

    def test_public_menu_exposes_fields_in_menu_order(self):
        response = APIClient().get(f"/api/restaurants/{self.restaurant.pk}/menu/")
        self.assertEqual(response.status_code, 200)
        items = response.data["menu_items"]
        self.assertEqual([i["name"] for i in items], ["Burger", "Fries"])
        self.assertEqual(items[0]["category"], "Burger")
        self.assertEqual(items[0]["description"], "Beef · cheese")
        self.assertEqual(items[0]["sort_order"], 1)
        self.assertNotIn("import_source", items[0])

    def test_dashboard_list_exposes_fields(self):
        response = self.dashboard().get("/api/dashboard/menu-items/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([i["name"] for i in response.data], ["Burger", "Fries"])
        self.assertEqual(response.data[1]["category"], "Sides")

    def test_dashboard_create_and_edit_fields(self):
        response = self.dashboard().post(
            "/api/dashboard/menu-items/",
            {"name": "Shake", "price": "4.00", "category": "  Drinks ", "description": "Vanilla", "sort_order": 5},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["category"], "Drinks")  # trimmed
        item = MenuItem.objects.get(pk=response.data["id"])
        self.assertEqual((item.description, item.sort_order, item.import_source), ("Vanilla", 5, ""))

        response = self.dashboard().patch(
            f"/api/dashboard/menu-items/{item.pk}/", {"description": "", "sort_order": 1}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        item.refresh_from_db()
        self.assertEqual((item.description, item.sort_order), ("", 1))

    def test_fields_optional_on_create(self):
        response = self.dashboard().post("/api/dashboard/menu-items/", {"name": "Plain", "price": "2.00"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual((response.data["category"], response.data["description"], response.data["sort_order"]), ("", "", 0))

    def test_dashboard_validation(self):
        for payload, field in [
            ({"description": "x" * 501}, "description"),
            ({"category": "x" * 61}, "category"),
            ({"sort_order": -1}, "sort_order"),
        ]:
            with self.subTest(field=field):
                response = self.dashboard().patch(f"/api/dashboard/menu-items/{self.first.pk}/", payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.data)

    def test_import_source_not_writable(self):
        self.dashboard().patch(f"/api/dashboard/menu-items/{self.first.pk}/", {"import_source": "x"}, format="json")
        self.first.refresh_from_db()
        self.assertEqual(self.first.import_source, "")
