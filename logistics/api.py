from rest_framework import permissions, serializers, viewsets

from workspaces.services import get_user_workspace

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

    def validate(self, attrs):
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            workspace = get_user_workspace(request.user)
            po = attrs.get("purchase_order") or (self.instance.purchase_order if self.instance else None)
            supplier = attrs.get("supplier") or (self.instance.supplier if self.instance else None)
            if po and po.workspace_id != workspace.id:
                raise serializers.ValidationError({"purchase_order": "Purchase order does not belong to your workspace."})
            if supplier and supplier.workspace_id != workspace.id:
                raise serializers.ValidationError({"supplier": "Supplier does not belong to your workspace."})
        return attrs


class ShipmentViewSet(viewsets.ModelViewSet):
    serializer_class = ShipmentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        workspace = get_user_workspace(self.request.user)
        return Shipment.objects.select_related("supplier", "purchase_order").filter(workspace=workspace)

    def perform_create(self, serializer):
        serializer.save(workspace=get_user_workspace(self.request.user))
