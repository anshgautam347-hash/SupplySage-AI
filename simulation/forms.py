from django import forms

from inventory.models import Product

from .monte_carlo import DEFAULT_ITERATIONS, MAX_ITERATIONS, MIN_ITERATIONS


class ScenarioSimulationForm(forms.Form):
    """Validated inputs for deterministic, Monte Carlo, and strategy simulation."""

    product = forms.ModelChoiceField(
        queryset=Product.objects.select_related("supplier").order_by("name"),
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
        empty_label=None,
    )
    demand_increase_pct = forms.FloatField(
        initial=25.0,
        min_value=-80.0,
        max_value=500.0,
        label="Demand Change (%)",
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm", "step": "1", "min": "-80", "max": "500"}
        ),
        help_text="Applied to daily demand (-80% to +500%).",
    )
    supplier_delay_days = forms.IntegerField(
        initial=5,
        min_value=0,
        max_value=180,
        label="Supplier Delay (Days)",
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm", "min": "0", "max": "180"}
        ),
        help_text="Added to baseline lead time (0 to 180 days).",
    )
    duration_days = forms.IntegerField(
        initial=30,
        min_value=1,
        max_value=180,
        label="Duration (Days)",
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm", "min": "1", "max": "180"}
        ),
        help_text="Simulation horizon (1 to 180 days).",
    )
    iterations = forms.IntegerField(
        required=False,
        initial=DEFAULT_ITERATIONS,
        min_value=MIN_ITERATIONS,
        max_value=MAX_ITERATIONS,
        label="Monte Carlo Iterations",
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
                "min": str(MIN_ITERATIONS),
                "max": str(MAX_ITERATIONS),
            }
        ),
        help_text=f"Stochastic runs ({MIN_ITERATIONS} to {MAX_ITERATIONS}).",
    )
