from rest_framework import serializers, viewsets

from .models import Shipment


class ShipmentSerializer(serializers.ModelSerializer):
    supplier_name = serializers.ReadOnlyField(source="supplier.name")
    po_number = serializers.ReadOnlyField(source="purchase_order.po_number")

    class Meta:
        model = Shipment
        fields = [
            "id",
            "reference",
            "purchase_order",
            "po_number",
            "supplier",
            "supplier_name",
            "origin",
            "destination",
            "carrier",
            "dispatch_date",
            "expected_arrival_date",
            "actual_arrival_date",
            "status",
            "delay_days",
            "selected_route",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class ShipmentViewSet(viewsets.ModelViewSet):
    queryset = Shipment.objects.select_related("supplier", "purchase_order").all()
    serializer_class = ShipmentSerializer
