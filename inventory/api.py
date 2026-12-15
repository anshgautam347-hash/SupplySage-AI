from rest_framework import serializers, viewsets

from .models import Product


class ProductSerializer(serializers.ModelSerializer):
    supplier_name = serializers.ReadOnlyField(source="supplier.name")
    stock_status = serializers.ReadOnlyField()
    stock_value = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "sku",
            "category",
            "current_stock",
            "reorder_level",
            "unit_price",
            "average_daily_demand",
            "supplier",
            "supplier_name",
            "supplier_lead_time_days",
            "stock_status",
            "stock_value",
            "is_demo",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class ProductViewSet(viewsets.ModelViewSet):
    """REST API endpoint for inventory products."""

    queryset = Product.objects.select_related("supplier").all()
    serializer_class = ProductSerializer
