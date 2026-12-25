from rest_framework import serializers, viewsets

from .models import PurchaseOrder


class PurchaseOrderSerializer(serializers.ModelSerializer):
    supplier_name = serializers.ReadOnlyField(source="supplier.name")
    product_sku = serializers.ReadOnlyField(source="product.sku")
    product_name = serializers.ReadOnlyField(source="product.name")
    outstanding_quantity = serializers.ReadOnlyField()

    class Meta:
        model = PurchaseOrder
        fields = [
            "id",
            "po_number",
            "supplier",
            "supplier_name",
            "product",
            "product_sku",
            "product_name",
            "ordered_quantity",
            "received_quantity",
            "outstanding_quantity",
            "unit_cost",
            "total_cost",
            "status",
            "expected_delivery_date",
            "actual_delivery_date",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "total_cost", "received_quantity", "created_at", "updated_at"]


class PurchaseOrderViewSet(viewsets.ModelViewSet):
    queryset = PurchaseOrder.objects.select_related("supplier", "product").all()
    serializer_class = PurchaseOrderSerializer
