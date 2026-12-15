from django.shortcuts import render

from inventory.models import Product

from .forms import ScenarioSimulationForm
from .services import (
    SIMULATION_DISCLAIMER,
    SimulationInput,
    build_simulation_plotly_chart,
    run_product_simulation,
)


def simulator_view(request):
    """Interactive deterministic what-if disruption simulator."""
    products = Product.objects.select_related("supplier").order_by("name")
    comparison = None
    chart_div = None
    portfolio_impacts = []

    if products.exists():
        if request.GET.get("product"):
            form = ScenarioSimulationForm(request.GET)
        else:
            form = ScenarioSimulationForm(
                initial={
                    "product": products.first().pk,
                    "demand_increase_pct": 25,
                    "supplier_delay_days": 5,
                    "duration_days": 30,
                }
            )

        if form.is_valid():
            selected_product = form.cleaned_data["product"]
            sim_input = SimulationInput(
                demand_increase_pct=form.cleaned_data["demand_increase_pct"],
                supplier_delay_days=form.cleaned_data["supplier_delay_days"],
                duration_days=form.cleaned_data["duration_days"],
            )
            comparison = run_product_simulation(selected_product, sim_input)
            chart_div = build_simulation_plotly_chart(comparison)

            # Quick stress-test across top products with the same scenario parameters
            for prod in products[:8]:
                comp = run_product_simulation(prod, sim_input)
                portfolio_impacts.append(comp)
        elif not request.GET.get("product"):
            # Initial clean page load before GET parameters are submitted
            default_product = products.first()
            sim_input = SimulationInput(
                demand_increase_pct=25.0,
                supplier_delay_days=5,
                duration_days=30,
            )
            comparison = run_product_simulation(default_product, sim_input)
            chart_div = build_simulation_plotly_chart(comparison)
            for prod in products[:8]:
                portfolio_impacts.append(run_product_simulation(prod, sim_input))
    else:
        form = ScenarioSimulationForm()

    return render(
        request,
        "simulation/simulator.html",
        {
            "form": form,
            "has_products": products.exists(),
            "comparison": comparison,
            "chart_div": chart_div,
            "portfolio_impacts": portfolio_impacts,
            "disclaimer": SIMULATION_DISCLAIMER,
            "active_nav": "simulation",
        },
    )
