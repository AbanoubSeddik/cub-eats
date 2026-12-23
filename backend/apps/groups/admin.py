from django.contrib import admin

from .models import GroupCartItem, GroupMember, GroupOrder


class GroupMemberInline(admin.TabularInline):
    model = GroupMember
    extra = 0
    readonly_fields = ("student", "position", "joined_at")


class GroupCartItemInline(admin.TabularInline):
    model = GroupCartItem
    extra = 0


@admin.register(GroupOrder)
class GroupOrderAdmin(admin.ModelAdmin):
    list_display = ("code", "restaurant", "host", "status", "scheduled_for", "created_at", "last_activity_at", "order")
    list_filter = ("status", "restaurant")
    search_fields = ("code", "host__phone_number", "host__name")
    readonly_fields = ("code", "created_at", "locked_at", "checked_out_at", "order")
    inlines = [GroupMemberInline, GroupCartItemInline]
