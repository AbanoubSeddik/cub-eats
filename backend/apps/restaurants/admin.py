from django.contrib import admin

from .models import MenuItem, Restaurant


class MenuItemInline(admin.TabularInline):
    model = MenuItem
    extra = 1


@admin.action(description="Regenerate dashboard token (invalidates the old link)")
def regenerate_dashboard_token(modeladmin, request, queryset):
    for restaurant in queryset:
        restaurant.regenerate_dashboard_token()
    modeladmin.message_user(request, f"Regenerated dashboard token for {queryset.count()} restaurant(s).")


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "dashboard_token")
    readonly_fields = ("dashboard_token",)
    inlines = [MenuItemInline]
    actions = [regenerate_dashboard_token]


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ("name", "restaurant", "price", "is_available")
    list_filter = ("restaurant", "is_available")
