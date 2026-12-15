from django import forms

from inventory.models import Product


class ScenarioSimulationForm(forms.Form):
    """Validated inputs for deterministic what-if supply chain simulation."""

    product = forms.ModelChoiceField(
        queryset=Product.objects.select_related("supplier").order_by("name"),
        widget=forms.Select(attrs={"class": "form-select"}),
        empty_label=None,
    )
    demand_increase_pct = forms.FloatField(
        initial=25.0,
        min_value=-80.0,
        max_value=500.0,
        label="Demand Change (%)",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "1", "min": "-80", "max": "500"}
        ),
        help_text="Percentage change applied to daily demand (e.g., 25 for +25% surge).",
    )
    supplier_delay_days = forms.IntegerField(
        initial=5,
        min_value=0,
        max_value=180,
        label="Supplier Delay (Days)",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "0", "max": "180"}
        ),
        help_text="Additional days added to the product's baseline supplier lead time.",
    )
    duration_days = forms.IntegerField(
        initial=30,
        min_value=1,
        max_value=180,
        label="Simulation Duration (Days)",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "1", "max": "180"}
        ),
        help_text="Number of days to simulate forward (1 to 180).",
    )
