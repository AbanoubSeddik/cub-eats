from django.db import models


class College(models.Model):
    """One of the 4 fixed campus colleges shown in the location picker."""

    name = models.CharField(max_length=100, unique=True)
    mascot = models.CharField(max_length=100)
    primary_color = models.CharField(max_length=7, help_text="Hex color, e.g. #FFD100")
    secondary_color = models.CharField(max_length=7, null=True, blank=True, help_text="Hex color, e.g. #6B2C91 (optional)")

    def __str__(self):
        return self.name


class DropPoint(models.Model):
    """A selectable drop-off point. Single-point colleges (Nordmetall, C3)
    have exactly one DropPoint with block_label=None; colleges with
    sub-blocks (Krupp, Mercator) have three (A/B/C). Order.drop_point always
    points here, never at College directly, so the FK is uniform either way.
    """

    college = models.ForeignKey(College, on_delete=models.CASCADE, related_name="drop_points")
    block_label = models.CharField(max_length=1, blank=True, null=True, help_text="A, B, C — null for single-point colleges")
    lat = models.DecimalField(max_digits=9, decimal_places=6)
    lng = models.DecimalField(max_digits=9, decimal_places=6)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["college", "block_label"], name="unique_block_per_college"),
        ]

    def __str__(self):
        return f"{self.college.name} {self.block_label}" if self.block_label else self.college.name
