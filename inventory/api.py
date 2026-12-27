from rest_framework import permissions, serializers, viewsets

from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .models import Product


class ProductSerializer(serializers.ModelSerializer):
    supplier_name = serializers.ReadOnlyField(source="supplier.name")
    stock_status = serializers.ReadOnlyField()
    stock_value = serializers.ReadOnlyField()
    available_stock = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "sku",
            "category",
            "current_stock",
            "reserved_stock",
            "available_stock",
            "in_transit_stock",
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

    def validate_supplier(self, supplier: Supplier):
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            workspace = get_user_workspace(request.user)
            if supplier.workspace_id != workspace.id:
                raise serializers.ValidationError("Selected supplier does not belong to your workspace.")
        return supplier

    def validate_sku(self, value: str):
        sku = value.strip().upper()
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            workspace = get_user_workspace(request.user)
            qs = Product.objects.filter(workspace=workspace, sku__iexact=sku)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(f"SKU '{sku}' already exists in your workspace.")
        return sku


class ProductViewSet(viewsets.ModelViewSet):
    """REST API endpoint for inventory products scoped to the user's workspace."""

    serializer_class = ProductSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        workspace = get_user_workspace(self.request.user)
        return Product.objects.select_related("supplier").filter(workspace=workspace)

    def perform_create(self, serializer):
        serializer.save(workspace=get_user_workspace(self.request.user))
