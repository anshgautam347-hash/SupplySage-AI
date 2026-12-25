from rest_framework import serializers, viewsets

from .models import Alert


class AlertSerializer(serializers.ModelSerializer):
    product_sku = serializers.ReadOnlyField(source="product.sku")
    supplier_name = serializers.ReadOnlyField(source="supplier.name")

    class Meta:
        model = Alert
        fields = [
            "id",
            "title",
            "alert_type",
            "severity",
            "product",
            "product_sku",
            "supplier",
            "supplier_name",
            "description",
            "supporting_metrics",
            "recommended_action",
            "is_read",
            "is_acknowledged",
            "created_at",
        ]


class AlertViewSet(viewsets.ModelViewSet):
    queryset = Alert.objects.select_related("product", "supplier").all()
    serializer_class = AlertSerializer
