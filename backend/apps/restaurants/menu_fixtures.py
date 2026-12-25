"""Real restaurant menus, transcribed from the restaurants' own printed/web
menus into `fixtures/menus/<slug>.json` (see CLAUDE.md "Real menus").

One file per restaurant:

    {
      "slug": "hafen-kebab",            # = base_slug(name), the public /r/<slug>
      "name": "Hafen Kebab",
      "description": "...",             # Restaurant.description, <= 200 chars
      "source": "Hafen_Kebab_Menu-2.pdf",   # provenance only, not imported
      "not_imported": ["..."],          # extras/add-ons etc. left out, for the record
      "items": [                        # in menu order -> MenuItem.sort_order
        {"category": "Pizza", "name": "Margherita (27 cm)", "price": "6.00",
         "description": "Tomato sauce · mozzarella · oregano"}
      ]
    }

`load_menu_fixtures()` reads and validates them; `import_menus` (the
management command) is the only writer. Validation is strict and runs on
every file before anything is written, so a typo in one file can't leave the
database half-imported.
"""

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .models import MENU_CATEGORY_MAX_LENGTH, MENU_DESCRIPTION_MAX_LENGTH
from .slugs import SLUG_MAX_LENGTH, base_slug

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "menus"

NAME_MAX_LENGTH = 150  # MenuItem.name / Restaurant.name
RESTAURANT_DESCRIPTION_MAX_LENGTH = 200  # Restaurant.description
MAX_PRICE = Decimal("9999.99")  # MenuItem.price: max_digits=6, decimal_places=2
_PRICE_RE = re.compile(r"^\d{1,4}\.\d{2}$")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_ITEM_KEYS = {"category", "name", "price", "description"}
_TOP_KEYS = {"slug", "name", "description", "source", "not_imported", "items"}


class MenuFixtureError(ValueError):
    pass


@dataclass(frozen=True)
class FixtureItem:
    name: str
    price: Decimal
    category: str
    description: str
    sort_order: int


@dataclass(frozen=True)
class MenuFixture:
    slug: str
    name: str
    description: str
    items: tuple
    path: Path


def _text(value, field, where, max_length, required):
    if not isinstance(value, str):
        raise MenuFixtureError(f"{where}: {field} must be a string")
    if value != value.strip() or "  " in value:
        raise MenuFixtureError(f"{where}: {field} has stray whitespace: {value!r}")
    if required and not value:
        raise MenuFixtureError(f"{where}: {field} is empty")
    if len(value) > max_length:
        raise MenuFixtureError(f"{where}: {field} is longer than {max_length} characters")
    if any(ord(ch) < 32 for ch in value):
        raise MenuFixtureError(f"{where}: {field} contains control characters")
    return value


def _price(value, where):
    # A string, never a JSON number: floats can't represent cents exactly.
    if not isinstance(value, str) or not _PRICE_RE.match(value):
        raise MenuFixtureError(f"{where}: price must be a string with exactly 2 decimals, e.g. \"8.50\", got {value!r}")
    try:
        price = Decimal(value)
    except InvalidOperation:  # pragma: no cover - the regex already guarantees a decimal
        raise MenuFixtureError(f"{where}: price {value!r} is not a number")
    if not (Decimal("0") < price <= MAX_PRICE):
        raise MenuFixtureError(f"{where}: price {value} must be > 0 and <= {MAX_PRICE}")
    return price


def parse_menu_fixture(data, path=None):
    """Validate one decoded fixture document and return a MenuFixture.
    Raises MenuFixtureError with a message naming the file and item."""
    where = str(path.name if path else "<fixture>")
    if not isinstance(data, dict):
        raise MenuFixtureError(f"{where}: top level must be an object")
    missing = {"slug", "name", "items"} - data.keys()
    if missing:
        raise MenuFixtureError(f"{where}: missing keys {sorted(missing)}")
    unknown = data.keys() - _TOP_KEYS
    if unknown:
        raise MenuFixtureError(f"{where}: unknown keys {sorted(unknown)}")

    name = _text(data["name"], "name", where, NAME_MAX_LENGTH, required=True)
    slug = data["slug"]
    if not isinstance(slug, str) or not _SLUG_RE.match(slug) or len(slug) > SLUG_MAX_LENGTH:
        raise MenuFixtureError(f"{where}: invalid slug {slug!r}")
    # The importer creates restaurants through the normal save() path, which
    # derives the slug from the name; the two must agree or a fresh
    # database would get a different public link than the file promises.
    if slug != base_slug(name):
        raise MenuFixtureError(f"{where}: slug {slug!r} does not match the name (expected {base_slug(name)!r})")
    if path is not None and path.stem != slug:
        raise MenuFixtureError(f"{where}: file name must be {slug}.json")
    description = _text(
        data.get("description", ""), "description", where, RESTAURANT_DESCRIPTION_MAX_LENGTH, required=False
    )

    raw_items = data["items"]
    if not isinstance(raw_items, list) or not raw_items:
        raise MenuFixtureError(f"{where}: items must be a non-empty list")
    items, seen = [], set()
    for index, raw in enumerate(raw_items):
        at = f"{where} item {index + 1}"
        if not isinstance(raw, dict):
            raise MenuFixtureError(f"{at}: must be an object")
        if {"name", "price"} - raw.keys():
            raise MenuFixtureError(f"{at}: name and price are required")
        if raw.keys() - _ITEM_KEYS:
            raise MenuFixtureError(f"{at}: unknown keys {sorted(raw.keys() - _ITEM_KEYS)}")
        item_name = _text(raw["name"], "name", at, NAME_MAX_LENGTH, required=True)
        if item_name in seen:
            raise MenuFixtureError(f"{at}: duplicate item name {item_name!r}")
        seen.add(item_name)
        items.append(
            FixtureItem(
                name=item_name,
                price=_price(raw["price"], f"{at} ({item_name})"),
                category=_text(raw.get("category", ""), "category", at, MENU_CATEGORY_MAX_LENGTH, required=False),
                description=_text(
                    raw.get("description", ""), "description", at, MENU_DESCRIPTION_MAX_LENGTH, required=False
                ),
                # 1-based, gaps-free, in file order. Hand-made items keep 0
                # and so sort before the imported menu.
                sort_order=index + 1,
            )
        )
    return MenuFixture(slug=slug, name=name, description=description, items=tuple(items), path=path)


def fixture_paths(directory=FIXTURE_DIR):
    return sorted(Path(directory).glob("*.json"))


def load_menu_fixtures(directory=FIXTURE_DIR):
    """Every fixture in `directory`, validated, sorted by slug."""
    fixtures = []
    for path in fixture_paths(directory):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise MenuFixtureError(f"{path.name}: invalid JSON ({exc})") from exc
        fixtures.append(parse_menu_fixture(data, path))
    slugs = [f.slug for f in fixtures]
    if len(slugs) != len(set(slugs)):
        raise MenuFixtureError("two fixture files use the same slug")
    return fixtures
