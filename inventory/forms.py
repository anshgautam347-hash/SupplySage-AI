from decimal import Decimal

from django import forms

from suppliers.models import Supplier

from .models import Product


class ProductForm(forms.ModelForm):
    """Validated form for adding and editing inventory products."""

    def __init__(self, *args, workspace=None, **kwargs):
        self.workspace = workspace
        super().__init__(*args, **kwargs)
        if workspace is not None:
            self.fields["supplier"].queryset = Supplier.objects.filter(workspace=workspace).order_by("name")

    class Meta:
        model = Product
        fields = [
            "name",
            "sku",
            "category",
            "current_stock",
            "reorder_level",
            "unit_price",
            "average_daily_demand",
            "supplier",
            "supplier_lead_time_days",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Industrial Sensor Array"}),
            "sku": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., ELEC-1001"}),
            "category": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Electronics"}),
            "current_stock": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "reorder_level": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "unit_price": forms.NumberInput(attrs={"class": "form-control", "min": "0.00", "step": "0.01"}),
            "average_daily_demand": forms.NumberInput(attrs={"class": "form-control", "min": "0.00", "step": "0.01"}),
            "supplier": forms.Select(attrs={"class": "form-select"}),
            "supplier_lead_time_days": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 365}),
        }

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        if not sku:
            raise forms.ValidationError("SKU cannot be blank.")
        qs = Product.objects.filter(sku__iexact=sku)
        if self.workspace is not None:
            qs = qs.filter(workspace=self.workspace)
        elif self.instance.workspace_id is not None:
            qs = qs.filter(workspace_id=self.instance.workspace_id)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f"A product with SKU '{sku}' already exists in your workspace.")
        return sku

    def clean_current_stock(self):
        val = self.cleaned_data["current_stock"]
        if val is None or val < 0:
            raise forms.ValidationError("Current stock cannot be negative.")
        return val

    def clean_reorder_level(self):
        val = self.cleaned_data["reorder_level"]
        if val is None or val < 0:
            raise forms.ValidationError("Reorder level cannot be negative.")
        return val

    def clean_unit_price(self):
        val = self.cleaned_data["unit_price"]
        if val is None or val < Decimal("0.00"):
            raise forms.ValidationError("Unit price cannot be negative.")
        return val

    def clean_average_daily_demand(self):
        val = self.cleaned_data["average_daily_demand"]
        if val is None or val < Decimal("0.00"):
            raise forms.ValidationError("Average daily demand cannot be negative.")
        return val
