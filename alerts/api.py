from rest_framework import permissions, serializers, viewsets

from workspaces.services import get_user_workspace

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
    serializer_class = AlertSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        workspace = get_user_workspace(self.request.user)
        return Alert.objects.select_related("product", "supplier").filter(workspace=workspace)

    def perform_create(self, serializer):
        serializer.save(workspace=get_user_workspace(self.request.user))
