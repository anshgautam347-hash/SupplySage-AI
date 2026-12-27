from django import forms

from .models import Supplier


class SupplierForm(forms.ModelForm):
    """Validated form for creating and updating supplier records."""

    def __init__(self, *args, workspace=None, **kwargs):
        self.workspace = workspace
        super().__init__(*args, **kwargs)

    class Meta:
        model = Supplier
        fields = [
            "name",
            "contact_person",
            "email",
            "phone",
            "location",
            "average_delivery_time",
            "reliability_score",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Pacific Rim Components"}),
            "contact_person": forms.TextInput(attrs={"class": "form-control", "placeholder": "Full name"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "placeholder": "contact@supplier.com"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "+1-555-0100"}),
            "location": forms.TextInput(attrs={"class": "form-control", "placeholder": "City, Country"}),
            "average_delivery_time": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 365}),
            "reliability_score": forms.NumberInput(
                attrs={"class": "form-control", "min": 0, "max": 100, "step": "0.1"}
            ),
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Supplier.objects.filter(name__iexact=name)
        if self.workspace is not None:
            qs = qs.filter(workspace=self.workspace)
        elif self.instance.workspace_id is not None:
            qs = qs.filter(workspace_id=self.instance.workspace_id)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("A supplier with this name already exists in your workspace.")
        return name
