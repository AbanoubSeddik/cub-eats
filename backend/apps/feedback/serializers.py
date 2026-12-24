import json

from django.conf import settings
from rest_framework import serializers

from .models import ProblemCategory, ProblemReport, RatingValue
from .services import rating_editable_until


class RatingInputSerializer(serializers.Serializer):
    value = serializers.ChoiceField(choices=RatingValue.choices)
    tags = serializers.ListField(child=serializers.CharField(max_length=30), required=False, default=list, max_length=8)
    comment = serializers.CharField(max_length=300, required=False, allow_blank=True, default="", trim_whitespace=True)


def rating_data(rating):
    if rating is None:
        return None
    return {
        "value": rating.value,
        "tags": rating.tags,
        "comment": rating.comment,
        "created_at": rating.created_at,
        "editable_until": rating_editable_until(rating),
    }


class ReportLineSerializer(serializers.Serializer):
    order_item_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    quantity = serializers.IntegerField(min_value=1, max_value=settings.ORDER_MAX_LINE_QUANTITY)


class ReportInputSerializer(serializers.Serializer):
    """Multipart (with an optional `photo`) or JSON. In multipart, `items`
    is a JSON-encoded string (FormData can't nest)."""

    category = serializers.ChoiceField(choices=ProblemCategory.choices)
    description = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="", trim_whitespace=True)
    items = serializers.JSONField(required=False, default=list)
    photo = serializers.FileField(required=False, allow_empty_file=False, max_length=200)

    def validate_items(self, value):
        if isinstance(value, str):
            try:
                value = json.loads(value or "[]")
            except ValueError:
                raise serializers.ValidationError("Invalid items.")
        if not isinstance(value, list) or len(value) > settings.ORDER_MAX_LINES:
            raise serializers.ValidationError("Invalid items.")
        lines = ReportLineSerializer(data=value, many=True)
        lines.is_valid(raise_exception=True)
        return lines.validated_data


def report_data(report):
    return {
        "id": report.id,
        "category": report.category,
        "category_label": report.get_category_display(),
        "description": report.description,
        "has_photo": bool(report.photo),
        "items": [
            {"order_item_id": item.order_item_id, "name": item.order_item.name, "quantity": item.quantity}
            for item in report.items.all()
        ],
        "status": report.status,
        "resolution": report.resolution,
        "resolution_label": report.get_resolution_display() if report.resolution else "",
        "resolution_message": report.resolution_note if report.status != "open" else "",
        "credits_granted": report.credits_granted,
        "created_at": report.created_at,
        "resolved_at": report.resolved_at,
    }


def report_summary(report: ProblemReport):
    return {"id": report.id, "category": report.category, "status": report.status, "resolution": report.resolution}
