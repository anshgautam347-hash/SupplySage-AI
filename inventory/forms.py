from decimal import Decimal

from django import forms

from suppliers.models import Supplier

from .models import Product


class ProductForm(forms.ModelForm):
    """Validated form for adding and editing inventory products.

    The supplier is typed as a name. If the name is new for this workspace,
    the supplier is created automatically using the product's lead time.
    """

    supplier_name = forms.CharField(
        label="Supplier",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Type supplier name, e.g., Sharma Electricals",
                "list": "supplier-options",
                "autocomplete": "off",
            }
        ),
    )

    def __init__(self, *args, workspace=None, **kwargs):
        self.workspace = workspace
        super().__init__(*args, **kwargs)
        # The supplier FK is filled in from the typed name in clean().
        self.fields["supplier"].required = False
        self.fields["supplier"].widget = forms.HiddenInput()
        if self.instance.pk and self.instance.supplier_id:
            self.fields["supplier_name"].initial = self.instance.supplier.name

    @property
    def supplier_names(self):
        """Existing supplier names for this workspace, used for suggestions."""
        if self.workspace is None:
            return []
        return list(
            Supplier.objects.filter(workspace=self.workspace).order_by("name").values_list("name", flat=True)
        )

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
            "supplier_lead_time_days": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 365}),
        }

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("supplier_name") or "").strip()
        if not name:
            self.add_error("supplier_name", "Please type the supplier name.")
            return cleaned
        if self.workspace is None:
            self.add_error("supplier_name", "No workspace is linked to this account.")
            return cleaned

        supplier = Supplier.objects.filter(workspace=self.workspace, name__iexact=name).first()
        if supplier is None:
            lead_time = cleaned.get("supplier_lead_time_days") or 7
            supplier = Supplier.objects.create(
                workspace=self.workspace,
                name=name,
                contact_person="",
                email="",
                phone="",
                location="",
                average_delivery_time=min(max(lead_time, 1), 365),
                reliability_score=Decimal("80.00"),
            )
        cleaned["supplier"] = supplier
        return cleaned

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
