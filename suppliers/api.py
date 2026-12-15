from rest_framework import serializers, viewsets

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


class SupplierViewSet(viewsets.ModelViewSet):
    """REST API endpoint for supplier records."""

    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer
