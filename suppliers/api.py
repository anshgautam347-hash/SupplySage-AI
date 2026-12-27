from rest_framework import permissions, serializers, viewsets

from workspaces.services import get_user_workspace

from .models import Supplier


class SupplierSerializer(serializers.ModelSerializer):
    reliability_tier = serializers.ReadOnlyField()

    class Meta:
        model = Supplier
        fields = [
            "id",
            "name",
            "contact_person",
            "email",
            "phone",
            "location",
            "average_delivery_time",
            "reliability_score",
            "reliability_tier",
            "is_demo",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_name(self, value: str):
        name = value.strip()
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            workspace = get_user_workspace(request.user)
            qs = Supplier.objects.filter(workspace=workspace, name__iexact=name)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("A supplier with this name already exists in your workspace.")
        return name


class SupplierViewSet(viewsets.ModelViewSet):
    """REST API endpoint for supplier records scoped to the user's workspace."""

    serializer_class = SupplierSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        workspace = get_user_workspace(self.request.user)
        return Supplier.objects.filter(workspace=workspace)

    def perform_create(self, serializer):
        serializer.save(workspace=get_user_workspace(self.request.user))
