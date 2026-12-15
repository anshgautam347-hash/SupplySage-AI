from django import forms
from django.utils import timezone

from .models import DemandRecord


class DemandRecordForm(forms.ModelForm):
    """Form for recording or updating a daily demand observation."""

    class Meta:
        model = DemandRecord
        fields = ["product", "date", "units_demanded"]
        widgets = {
            "product": forms.Select(attrs={"class": "form-select"}),
            "date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "units_demanded": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.initial.get("date"):
            self.initial["date"] = timezone.localdate()

    def clean_units_demanded(self):
        units = self.cleaned_data["units_demanded"]
        if units is None or units < 0:
            raise forms.ValidationError("Units demanded cannot be negative.")
        return units
