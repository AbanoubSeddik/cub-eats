import colorsys
import hashlib
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from PIL import Image

from apps.restaurants.models import MenuItem, Restaurant

# 3 restaurants on top of the existing Campus Kebab House / Bremen Pizza Co.
# Conditions are deliberately varied across all 5, not just added in bulk —
# see each restaurant's inline note for what it's specifically exercising.
# Item tuples: (name, price, is_available, has_image).
RESTAURANTS = [
    {
        "name": "Wok This Way",
        "is_active": True,
        "has_image": True,
        # Open + real photo, plus a couple of item-level photos — the
        # "everything has a photo" case.
        "items": [
            ("Pad Thai", "8.50", True, True),
            ("Kung Pao Chicken", "9.00", True, False),
            ("Beef Chow Mein", "9.50", True, False),
            ("Vegetable Fried Rice", "7.00", True, False),
            ("Sweet & Sour Pork", "8.80", False, False),  # unavailable
            ("Teriyaki Salmon", "12.50", True, True),
            ("Spring Rolls", "4.50", True, False),
            ("Edamame", "3.50", True, False),
            ("Prawn Crackers", "2.50", True, False),
            ("Thai Iced Tea", "3.00", True, False),
            ("Jasmine Green Tea", "2.00", True, False),
            ("Coconut Water", "3.50", True, False),
        ],
    },
    {
        "name": "Green Bowl Co.",
        "is_active": False,  # closed by default — see task: at least one of
        # the 3 new restaurants must default closed, so the open/closed mix
        # is visible in the list, not just open ones. Paired with a real
        # photo (not the no-photo default) so "closed + photo" is also a
        # combo actually seen, not just "closed + gradient".
        "has_image": True,
        "items": [
            ("Buddha Bowl", "8.90", True, False),
            ("Quinoa Power Bowl", "9.50", True, False),
            ("Grilled Chicken Bowl", "10.00", True, False),
            ("Falafel Bowl", "8.50", True, False),
            ("Salmon Poke Bowl", "13.90", True, False),
            ("Tofu Teriyaki Bowl", "9.20", False, False),  # unavailable
            ("Sweet Potato Fries", "4.00", True, False),
            ("Avocado Toast", "5.50", True, False),
            ("Mixed Greens Side Salad", "3.80", True, False),
            ("Green Detox Smoothie", "5.00", True, False),
            ("Fresh Orange Juice", "4.20", True, False),
            ("Kombucha", "4.80", True, False),
            ("Sparkling Water", "2.20", True, False),
        ],
    },
    {
        "name": "Bella Burger",
        "is_active": True,
        # No restaurant-level photo (gradient-identity fallback), but a
        # couple of items DO have one — "restaurant has no photo but some
        # of its items do" is its own combo, worth seeing alongside the
        # simpler all-or-nothing cases above.
        "has_image": False,
        "items": [
            ("Classic Cheeseburger", "7.50", True, True),
            ("Bacon BBQ Burger", "9.00", True, False),
            ("Veggie Burger", "7.00", True, False),
            ("Double Smash Burger", "11.50", True, True),
            ("Chicken Burger", "8.20", True, False),
            ("Spicy Jalapeño Burger", "8.80", True, False),
            ("Fries", "3.00", True, False),
            ("Onion Rings", "3.80", True, False),
            ("Loaded Fries", "5.50", True, False),
            ("Coleslaw", "2.80", True, False),
            ("Milkshake", "4.50", True, False),
            ("Cola", "2.50", True, False),
            ("Lemonade", "2.80", True, False),
            ("Root Beer Float", "5.20", False, False),  # unavailable
        ],
    },
]


def _placeholder_image(seed):
    """A deterministic solid-color JPEG, generated locally with Pillow —
    not fetched from a network image host. This is throwaway dev seed
    data (not representing a real place), so it doesn't need to follow
    CLAUDE.md's real-restaurant imagery policy, but it does need to work
    offline and be reproducible on every machine that runs this command,
    which a network-fetched placeholder wouldn't guarantee."""
    hue = (int(hashlib.md5(seed.encode()).hexdigest(), 16) % 360) / 360
    r, g, b = colorsys.hsv_to_rgb(hue, 0.55, 0.85)
    image = Image.new("RGB", (640, 400), (int(r * 255), int(g * 255), int(b * 255)))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    return ContentFile(buffer.getvalue(), name=f"{seed.lower().replace(' ', '_')}.jpg")


class Command(BaseCommand):
    help = (
        "Seed 3 additional dev/test restaurants with fuller menus (10-15 "
        "items each), on top of the existing Campus Kebab House / Bremen "
        "Pizza Co. This is the standard way to reset/repopulate dev "
        "restaurant data going forward, not a one-off script — conditions "
        "(open/closed, photo/no-photo, available/unavailable, price spread) "
        "are deliberately varied to stress-test existing UI paths with a "
        "realistic dataset. Idempotent — safe to re-run without creating "
        "duplicates; existing restaurants/items are updated in place, and "
        "an already-attached image is never regenerated or re-attached."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        for entry in RESTAURANTS:
            restaurant, created = Restaurant.objects.update_or_create(
                name=entry["name"],
                defaults={"is_active": entry["is_active"]},
            )
            self.stdout.write(f"{'Created' if created else 'Updated'} restaurant: {restaurant.name}")

            if entry["has_image"] and not restaurant.image:
                restaurant.image.save(f"{restaurant.name}.jpg", _placeholder_image(restaurant.name), save=True)
                self.stdout.write("  Attached placeholder image")

            for name, price, is_available, has_image in entry["items"]:
                item, item_created = MenuItem.objects.update_or_create(
                    restaurant=restaurant,
                    name=name,
                    defaults={"price": price, "is_available": is_available},
                )
                if has_image and not item.image:
                    item.image.save(f"{restaurant.name}_{name}.jpg", _placeholder_image(f"{restaurant.name} {name}"), save=True)
                verb = "Created" if item_created else "Updated"
                availability = "" if is_available else " (unavailable)"
                self.stdout.write(f"  {verb} item: {name} — €{price}{availability}")

        self.stdout.write(self.style.SUCCESS("Dev restaurant seed complete."))
