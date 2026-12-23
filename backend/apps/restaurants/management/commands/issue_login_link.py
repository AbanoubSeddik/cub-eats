"""Issue a fresh magic link for a restaurant dashboard or a driver.

Only token hashes are stored, so an existing link can't be looked up again.
This regenerates the token (the old link stops working and open sessions are
logged out) and prints the new link. Meant for local development and ops.
Day-to-day, restaurants use Manage → "Dashboard link" / "Regenerate & share
link", and Django admin has the same actions.

    python manage.py issue_login_link --restaurant <id or slug>
    python manage.py issue_login_link --driver <id>
"""

from django.core.management.base import BaseCommand, CommandError

from apps.restaurants.models import Driver, Restaurant
from apps.restaurants.serializers import dashboard_login_url, driver_login_url


class Command(BaseCommand):
    help = "Regenerate and print a restaurant-dashboard or driver magic link (invalidates the old one)."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--restaurant", help="Restaurant id or slug")
        group.add_argument("--driver", type=int, help="Driver id")

    def handle(self, *args, **options):
        if options["restaurant"]:
            ref = options["restaurant"]
            lookup = {"pk": int(ref)} if ref.isdigit() else {"slug": ref}
            restaurant = Restaurant.objects.filter(**lookup).first()
            if restaurant is None:
                raise CommandError(f"No restaurant {ref!r}")
            url = dashboard_login_url(restaurant.regenerate_dashboard_token())
            label = restaurant.name
        else:
            driver = Driver.objects.filter(pk=options["driver"]).first()
            if driver is None:
                raise CommandError(f"No driver {options['driver']}")
            if not driver.is_active:
                self.stderr.write("Warning: this driver is inactive; the link won't work until reactivated.")
            url = driver_login_url(driver.regenerate_token())
            label = str(driver)
        self.stdout.write(f"New login link for {label} (the previous link no longer works):\n{url}")
