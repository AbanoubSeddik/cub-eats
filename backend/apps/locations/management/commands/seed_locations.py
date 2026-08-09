from django.core.management.base import BaseCommand
from django.db import transaction

from apps.locations.models import College, DropPoint

# Coordinates and colors from CLAUDE.md.
COLLEGES = [
    {
        "name": "Nordmetall",
        "mascot": "Polar bear",
        "primary_color": "#FFD100",
        "secondary_color": "#6B2C91",
        "drop_points": [(None, "53.168394", "8.654155")],
    },
    {
        "name": "Krupp",
        "mascot": "Phoenix",
        "primary_color": "#E63946",
        "secondary_color": None,
        "drop_points": [
            ("A", "53.167241", "8.652965"),
            ("B", "53.167193", "8.653437"),
            ("C", "53.167153", "8.653800"),
            # No "D" — intentional, per the source of these coordinates.
            ("E", "53.168039", "8.652761"),
            ("F", "53.168170", "8.651534"),
        ],
    },
    {
        "name": "Mercator",
        "mascot": "Cat",
        "primary_color": "#1E63C4",
        "secondary_color": None,
        "drop_points": [
            ("A", "53.166976", "8.654829"),
            ("B", "53.166914", "8.655274"),
            ("C", "53.166864", "8.655748"),
        ],
    },
    {
        "name": "C3",
        "mascot": "Dragon",
        "primary_color": "#2E8B57",
        "secondary_color": None,
        "drop_points": [(None, "53.166206", "8.656202")],
    },
]


class Command(BaseCommand):
    help = "Seed the 4 fixed campus colleges and their drop points (idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        for entry in COLLEGES:
            college, created = College.objects.update_or_create(
                name=entry["name"],
                defaults={
                    "mascot": entry["mascot"],
                    "primary_color": entry["primary_color"],
                    "secondary_color": entry["secondary_color"],
                },
            )
            self.stdout.write(f"{'Created' if created else 'Updated'} college: {college.name}")

            for block_label, lat, lng in entry["drop_points"]:
                drop_point, dp_created = DropPoint.objects.update_or_create(
                    college=college,
                    block_label=block_label,
                    defaults={"lat": lat, "lng": lng},
                )
                label = block_label or "(single point)"
                self.stdout.write(f"  {'Created' if dp_created else 'Updated'} drop point: {label} @ ({lat}, {lng})")

        self.stdout.write(self.style.SUCCESS("Location seed complete."))
