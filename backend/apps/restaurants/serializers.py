from rest_framework import serializers

from .models import MenuItem, Restaurant


class MenuItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = MenuItem
        fields = ["id", "name", "price", "is_available", "image_url"]


class RestaurantListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Restaurant
        fields = ["id", "name", "image_url", "is_active"]


class RestaurantMenuSerializer(serializers.ModelSerializer):
    menu_items = serializers.SerializerMethodField()

    class Meta:
        model = Restaurant
        fields = ["id", "name", "image_url", "is_active", "menu_items"]

    def get_menu_items(self, restaurant):
        available = restaurant.menu_items.filter(is_available=True)
        return MenuItemSerializer(available, many=True).data
