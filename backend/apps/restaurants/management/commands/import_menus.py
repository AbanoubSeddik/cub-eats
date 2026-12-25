"""Load the real restaurant menus from apps/restaurants/fixtures/menus/ into
the database (see CLAUDE.md "Real menus").

    python manage.py import_menus                         # all restaurants
    python manage.py import_menus --restaurant hafen-kebab
    python manage.py import_menus --dry-run               # show what would change

Idempotent: restaurants are matched by slug, menu items by (restaurant,
name). Rules:

- A missing restaurant is created through the normal model save (slug and
  dashboard token generated there, the same path as Django admin), with no
  onboarding row, so it is listed like any founder-created restaurant. It
  starts **closed** (`is_active=False`) so nobody can order before the
  restaurant has its dashboard link; open it from the dashboard or admin.
  Nothing about an existing restaurant is changed except a blank
  description, which is filled in.
- Items are created available. On an existing item, price, category,
  description and sort order are updated to the file; availability is left
  alone (it may be "sold out" on purpose).
- An item this command imported earlier that is no longer in the file is
  marked unavailable, never deleted (past orders reference it). Items the
  restaurant created by hand are never touched unless the file has an item
  with the same name.
- No dashboard token is printed. Send the restaurant its link with
  `python manage.py issue_login_link --restaurant <slug>`.
"""

from dataclasses import dataclass, field

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.restaurants.menu_fixtures import FIXTURE_DIR, MenuFixtureError, load_menu_fixtures
from apps.restaurants.models import MenuItem, Restaurant

UPDATABLE_FIELDS = ("price", "category", "description", "sort_order")


@dataclass
class Plan:
    fixture: object
    restaurant: Restaurant | None
    fill_description: bool = False
    create: list = field(default_factory=list)  # FixtureItem
    update: list = field(default_factory=list)  # (MenuItem, FixtureItem, [changed fields])
    unchanged: int = 0
    retire: list = field(default_factory=list)  # MenuItem -> is_available=False
    notes: list = field(default_factory=list)

    @property
    def has_changes(self):
        return bool(self.restaurant is None or self.fill_description or self.create or self.update or self.retire)


def build_plan(fixture):
    """Read-only: work out what importing `fixture` would change."""
    restaurant = Restaurant.objects.filter(slug=fixture.slug).first()
    plan = Plan(fixture=fixture, restaurant=restaurant)
    if restaurant is None:
        clash = Restaurant.objects.filter(name=fixture.name).first()
        if clash is not None:
            raise CommandError(
                f"{fixture.slug}: a restaurant named {fixture.name!r} already exists with slug "
                f"{clash.slug!r}. Rename one of them or fix the slug in admin, then re-run."
            )
        plan.create = list(fixture.items)
        return plan

    if restaurant.name != fixture.name:
        plan.notes.append(f"name differs (database {restaurant.name!r}, file {fixture.name!r}); left as is")
    plan.fill_description = not restaurant.description and bool(fixture.description)

    by_name = {}
    for item in restaurant.menu_items.order_by("pk"):
        # Several hand-made items can share a name; prefer the one this
        # importer owns, else the oldest.
        current = by_name.get(item.name)
        if current is None or (item.import_source == fixture.slug and current.import_source != fixture.slug):
            by_name[item.name] = item

    wanted = set()
    for fitem in fixture.items:
        wanted.add(fitem.name)
        item = by_name.get(fitem.name)
        if item is None:
            plan.create.append(fitem)
            continue
        changed = [f for f in UPDATABLE_FIELDS if getattr(item, f) != getattr(fitem, f)]
        if item.import_source != fixture.slug:
            changed.append("import_source")
        if changed:
            plan.update.append((item, fitem, changed))
        else:
            plan.unchanged += 1

    plan.retire = list(
        restaurant.menu_items.filter(import_source=fixture.slug, is_available=True)
        .exclude(name__in=wanted)
        .order_by("pk")
    )
    return plan


def apply_plan(plan):
    fixture = plan.fixture
    restaurant = plan.restaurant
    if restaurant is None:
        # The normal creation path: Restaurant.save() derives the slug from
        # the name and generates the dashboard token (kept only as a hash).
        restaurant = Restaurant.objects.create(name=fixture.name, description=fixture.description, is_active=False)
        if restaurant.slug != fixture.slug:  # guarded by the fixture validator; belt and braces
            raise CommandError(f"{fixture.slug}: created restaurant got slug {restaurant.slug!r}")
    elif plan.fill_description:
        restaurant.description = fixture.description
        restaurant.save(update_fields=["description"])

    for fitem in plan.create:
        MenuItem.objects.create(
            restaurant=restaurant,
            name=fitem.name,
            price=fitem.price,
            category=fitem.category,
            description=fitem.description,
            sort_order=fitem.sort_order,
            is_available=True,
            import_source=fixture.slug,
        )
    for item, fitem, changed in plan.update:
        for f in UPDATABLE_FIELDS:
            setattr(item, f, getattr(fitem, f))
        item.import_source = fixture.slug
        item.save(update_fields=[*UPDATABLE_FIELDS, "import_source"])
    for item in plan.retire:
        item.is_available = False
        item.save(update_fields=["is_available"])


class Command(BaseCommand):
    help = "Import the real restaurant menus from apps/restaurants/fixtures/menus/ (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--restaurant", metavar="SLUG", help="Only this restaurant (fixture slug).")
        parser.add_argument("--dry-run", action="store_true", help="Show what would change; write nothing.")
        parser.add_argument("--dir", default=str(FIXTURE_DIR), help="Fixture directory (default: the bundled menus).")

    def handle(self, *args, **options):
        try:
            fixtures = load_menu_fixtures(options["dir"])
        except MenuFixtureError as exc:
            raise CommandError(f"Invalid menu fixture: {exc}")
        if options["restaurant"]:
            fixtures = [f for f in fixtures if f.slug == options["restaurant"]]
            if not fixtures:
                raise CommandError(f"No menu fixture with slug {options['restaurant']!r}")
        if not fixtures:
            raise CommandError(f"No menu fixtures found in {options['dir']}")

        dry_run = options["dry_run"]
        with transaction.atomic():
            plans = [build_plan(f) for f in fixtures]
            if not dry_run:
                for plan in plans:
                    apply_plan(plan)

        self._summary(plans, dry_run)

    def _summary(self, plans, dry_run):
        w = self.stdout.write
        w(("DRY RUN, nothing written. " if dry_run else "") + "Menu import summary:")
        created = []
        for plan in plans:
            f = plan.fixture
            state = "new restaurant (created closed)" if plan.restaurant is None else "existing restaurant"
            w(f"  {f.name} [{f.slug}], {state}: {len(f.items)} items in file")
            w(
                f"    created {len(plan.create)}, updated {len(plan.update)}, unchanged {plan.unchanged}, "
                f"marked unavailable {len(plan.retire)}"
            )
            if plan.fill_description:
                w("    description filled in")
            for item, _fitem, changed in plan.update:
                w(f"    ~ {item.name}: {', '.join(changed)}")
            for item in plan.retire:
                w(f"    - {item.name}: no longer in the file, marked unavailable")
            for note in plan.notes:
                w(f"    note: {note}")
            if plan.restaurant is None:
                created.append(f.slug)
        if not any(p.has_changes for p in plans):
            w("Nothing to change.")
        if created and not dry_run:
            w("New restaurants have no dashboard link yet. Issue one per restaurant with:")
            for slug in created:
                w(f"    python manage.py issue_login_link --restaurant {slug}")
