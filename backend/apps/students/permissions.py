from rest_framework.permissions import BasePermission

from .models import Student


class IsAuthenticatedStudent(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.user, Student)
