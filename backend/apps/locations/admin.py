from django.contrib import admin

from .models import College, DropPoint


class DropPointInline(admin.TabularInline):
    model = DropPoint
    extra = 0


@admin.register(College)
class CollegeAdmin(admin.ModelAdmin):
    list_display = ("name", "mascot", "primary_color", "secondary_color")
    inlines = [DropPointInline]


@admin.register(DropPoint)
class DropPointAdmin(admin.ModelAdmin):
    list_display = ("college", "block_label", "lat", "lng")
    list_filter = ("college",)
