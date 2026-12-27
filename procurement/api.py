from rest_framework import permissions, serializers, viewsets

from workspaces.services import get_user_workspace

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

    def validate(self, attrs):
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            workspace = get_user_workspace(request.user)
            supplier = attrs.get("supplier") or (self.instance.supplier if self.instance else None)
            product = attrs.get("product") or (self.instance.product if self.instance else None)
            if supplier and supplier.workspace_id != workspace.id:
                raise serializers.ValidationError({"supplier": "Supplier does not belong to your workspace."})
            if product and product.workspace_id != workspace.id:
                raise serializers.ValidationError({"product": "Product does not belong to your workspace."})
        return attrs


class PurchaseOrderViewSet(viewsets.ModelViewSet):
    serializer_class = PurchaseOrderSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        workspace = get_user_workspace(self.request.user)
        return PurchaseOrder.objects.select_related("supplier", "product").filter(workspace=workspace)

    def perform_create(self, serializer):
        serializer.save(
            workspace=get_user_workspace(self.request.user),
            created_by=self.request.user,
        )
