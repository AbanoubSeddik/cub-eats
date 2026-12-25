from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.features.models import Audience, FeatureFlag
from apps.features.services import flag_enabled, flags_for, rollout_bucket
from apps.orders.tests.helpers import LOCMEM_CACHES, make_restaurant, make_student
from apps.restaurants.models import Driver


@override_settings(CACHES=LOCMEM_CACHES)
class FeatureFlagTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.url = reverse("feature-flags")

    def get(self, app=None, token=None):
        params = {"app": app} if app else {}
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.client.get(self.url, params, **headers)


class EvaluationTests(FeatureFlagTestCase):
    def test_master_switch_and_audience(self):
        FeatureFlag.objects.create(key="off", enabled=False)
        FeatureFlag.objects.create(key="everyone", enabled=True)
        FeatureFlag.objects.create(key="students-only", enabled=True, audience=Audience.STUDENTS)
        FeatureFlag.objects.create(key="drivers-only", enabled=True, audience=Audience.DRIVERS)
        self.assertEqual(
            flags_for(Audience.STUDENTS), {"off": False, "everyone": True, "students-only": True}
        )
        self.assertEqual(flags_for(Audience.DRIVERS), {"off": False, "everyone": True, "drivers-only": True})
        self.assertEqual(flags_for(None), {"off": False, "everyone": True})

    def test_anonymous_only_gets_100_percent(self):
        FeatureFlag.objects.create(key="half", enabled=True, rollout_percentage=50)
        FeatureFlag.objects.create(key="full", enabled=True, rollout_percentage=100)
        FeatureFlag.objects.create(key="zero", enabled=True, rollout_percentage=0)
        self.assertEqual(flags_for(Audience.STUDENTS, None), {"half": False, "full": True, "zero": False})

    def test_rollout_is_stable_and_roughly_proportional(self):
        FeatureFlag.objects.create(key="exp", enabled=True, rollout_percentage=30)
        first = [flags_for(Audience.STUDENTS, f"student:{i}")["exp"] for i in range(2000)]
        again = [flags_for(Audience.STUDENTS, f"student:{i}")["exp"] for i in range(2000)]
        self.assertEqual(first, again)
        share = sum(first) / len(first)
        self.assertGreater(share, 0.25)
        self.assertLess(share, 0.35)

    def test_rollout_widening_keeps_existing_users(self):
        """Raising 10% → 40% never takes the feature away from someone who had it."""
        flag = FeatureFlag.objects.create(key="grow", enabled=True, rollout_percentage=10)
        had = {i for i in range(1000) if flags_for(Audience.STUDENTS, f"student:{i}")["grow"]}
        flag.rollout_percentage = 40
        flag.save()
        has = {i for i in range(1000) if flags_for(Audience.STUDENTS, f"student:{i}")["grow"]}
        self.assertTrue(had <= has)
        self.assertGreater(len(has), len(had))

    def test_buckets_differ_per_key(self):
        a = [rollout_bucket("a", f"student:{i}") for i in range(200)]
        b = [rollout_bucket("b", f"student:{i}") for i in range(200)]
        self.assertNotEqual(a, b)
        self.assertTrue(all(0 <= x < 100 for x in a + b))

    def test_flag_enabled_helper(self):
        student, _ = make_student()
        restaurant = make_restaurant()
        driver = Driver.objects.create(restaurant=restaurant, name="Dana")
        FeatureFlag.objects.create(key="s", enabled=True, audience=Audience.STUDENTS)
        FeatureFlag.objects.create(key="r", enabled=True, audience=Audience.RESTAURANTS)
        self.assertTrue(flag_enabled("s", student))
        self.assertFalse(flag_enabled("s", restaurant))
        self.assertFalse(flag_enabled("s", None))
        self.assertTrue(flag_enabled("r", restaurant))
        self.assertFalse(flag_enabled("r", driver))
        self.assertFalse(flag_enabled("missing", student))
        self.assertTrue(flag_enabled("missing", student, default=True))

    def test_flag_enabled_rollout_matches_bucket(self):
        student, _ = make_student()
        FeatureFlag.objects.create(key="p", enabled=True, rollout_percentage=50)
        expected = rollout_bucket("p", f"student:{student.pk}") < 50
        self.assertEqual(flag_enabled("p", student), expected)

    def test_cache_dropped_on_save_and_delete(self):
        flag = FeatureFlag.objects.create(key="live", enabled=False)
        self.assertFalse(flag_enabled("live"))
        flag.enabled = True
        flag.save()
        self.assertTrue(flag_enabled("live"))
        flag.delete()
        self.assertFalse(flag_enabled("live"))

    def test_key_and_rollout_validation(self):
        with self.assertRaises(ValidationError):
            FeatureFlag(key="Bad Key!", enabled=True).full_clean()
        with self.assertRaises(ValidationError):
            FeatureFlag(key="ok", rollout_percentage=101).full_clean()
        FeatureFlag(key="group-orders.v2", rollout_percentage=0).full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            FeatureFlag.objects.create(key="too-much", rollout_percentage=150)


class EndpointTests(FeatureFlagTestCase):
    def setUp(self):
        super().setUp()
        FeatureFlag.objects.create(key="everyone", enabled=True)
        FeatureFlag.objects.create(key="students-half", enabled=True, audience=Audience.STUDENTS, rollout_percentage=50)
        FeatureFlag.objects.create(key="dash", enabled=True, audience=Audience.RESTAURANTS)

    def test_anonymous_student_app(self):
        response = self.get("student")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["audience"], "students")
        self.assertEqual(body["flags"], {"everyone": True, "students-half": False})
        self.assertEqual(body["refresh_seconds"], 300)
        self.assertIn("public", response["Cache-Control"])
        self.assertIn("Authorization", response["Vary"])

    def test_signed_in_student_gets_their_bucket(self):
        student, token = make_student()
        expected = rollout_bucket("students-half", f"student:{student.pk}") < 50
        response = self.get("student", token)
        self.assertEqual(response.json()["flags"]["students-half"], expected)
        self.assertIn("private", response["Cache-Control"])

    def test_some_signed_in_students_get_the_half_flag(self):
        results = {self.get("student", make_student(name=f"S{i}")[1]).json()["flags"]["students-half"] for i in range(40)}
        self.assertEqual(results, {True, False})

    def test_bad_or_wrong_type_token_is_anonymous_not_401(self):
        restaurant = make_restaurant()
        for token in ("not-a-token", "00000000-0000-0000-0000-000000000000", restaurant.dashboard_token):
            response = self.get("student", token)
            self.assertEqual(response.status_code, 200)
            self.assertIn("public", response["Cache-Control"])
            self.assertFalse(response.json()["flags"]["students-half"])

    def test_dashboard_and_driver_audiences(self):
        restaurant = make_restaurant()
        body = self.get("dashboard", restaurant.dashboard_token).json()
        self.assertEqual(body["audience"], "restaurants")
        self.assertEqual(body["flags"], {"everyone": True, "dash": True})
        self.assertEqual(self.get("driver").json()["flags"], {"everyone": True})

    def test_unknown_app_gets_only_all_flags(self):
        self.assertEqual(self.get("nope").json(), {"audience": "all", "flags": {"everyone": True}, "refresh_seconds": 300})
        self.assertEqual(self.get().json()["flags"], {"everyone": True})

    def test_read_only(self):
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.client, method)(self.url).status_code, 405)

    def test_no_personal_data_in_response(self):
        student, token = make_student()
        body = self.get("student", token).json()
        self.assertEqual(set(body), {"audience", "flags", "refresh_seconds"})
        self.assertTrue(all(isinstance(v, bool) for v in body["flags"].values()))
        self.assertNotIn(student.phone_number, str(body))
