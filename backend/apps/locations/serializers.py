from rest_framework import serializers

from .models import College, DropPoint


class DropPointSerializer(serializers.ModelSerializer):
    class Meta:
        model = DropPoint
        fields = ["id", "block_label", "lat", "lng"]


class CollegeSerializer(serializers.ModelSerializer):
    drop_points = DropPointSerializer(many=True, read_only=True)

    class Meta:
        model = College
        fields = ["id", "name", "mascot", "primary_color", "secondary_color", "drop_points"]
