from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny

from .models import College
from .serializers import CollegeSerializer


class CollegeListView(ListAPIView):
    """GET /api/colleges/ — the 4 fixed colleges with their drop points, for
    the location picker (map pins + mirrored list)."""

    permission_classes = [AllowAny]
    serializer_class = CollegeSerializer
    queryset = College.objects.prefetch_related("drop_points").all()
