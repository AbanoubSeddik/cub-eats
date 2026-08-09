from django.contrib import admin

from .models import Student, StudentSession


class StudentSessionInline(admin.TabularInline):
    model = StudentSession
    extra = 0
    readonly_fields = ("token", "created_at")
    can_delete = True


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("phone_number", "created_at")
    inlines = [StudentSessionInline]


@admin.register(StudentSession)
class StudentSessionAdmin(admin.ModelAdmin):
    list_display = ("student", "token", "created_at")
    readonly_fields = ("token",)
