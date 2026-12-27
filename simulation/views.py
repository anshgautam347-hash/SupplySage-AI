from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from inventory.models import Product
from workspaces.services import get_user_workspace

from .forms import ScenarioSimulationForm
from .monte_carlo import DEFAULT_ITERATIONS, MonteCarloInput, run_monte_carlo_simulation
from .services import (
    SIMULATION_DISCLAIMER,
    SimulationInput,
    build_simulation_plotly_chart,
    run_product_simulation,
)
from .strategy import compare_inventory_strategies


@login_required
def simulator_view(request):
    """Interactive deterministic, Monte Carlo, and strategy-comparison simulator scoped to workspace."""
    workspace = get_user_workspace(request.user)
    products = Product.objects.select_related("supplier").filter(workspace=workspace).order_by("name")
    comparison = None
    mc_result = None
    strategy_comparison = None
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
                    "iterations": DEFAULT_ITERATIONS,
                }
            )
        form.fields["product"].queryset = products

        selected_product = None
        sim_input = None
        iterations = DEFAULT_ITERATIONS

        if form.is_valid():
            selected_product = form.cleaned_data["product"]
            sim_input = SimulationInput(
                demand_increase_pct=form.cleaned_data["demand_increase_pct"],
                supplier_delay_days=form.cleaned_data["supplier_delay_days"],
                duration_days=form.cleaned_data["duration_days"],
            )
            iterations = form.cleaned_data.get("iterations") or DEFAULT_ITERATIONS
        elif not request.GET.get("product"):
            selected_product = products.first()
            sim_input = SimulationInput(
                demand_increase_pct=25.0,
                supplier_delay_days=5,
                duration_days=30,
            )

        if selected_product and sim_input:
            comparison = run_product_simulation(selected_product, sim_input)
            chart_div = build_simulation_plotly_chart(comparison)

            mc_input = MonteCarloInput(
                demand_increase_pct=sim_input.demand_increase_pct,
                supplier_delay_days=sim_input.supplier_delay_days,
                duration_days=sim_input.duration_days,
                iterations=iterations,
                random_seed=42,
            )
            mc_result = run_monte_carlo_simulation(selected_product, mc_input)
            strategy_comparison = compare_inventory_strategies(selected_product, mc_input)

            for prod in products[:6]:
                portfolio_impacts.append(run_product_simulation(prod, sim_input))
    else:
        form = ScenarioSimulationForm()
        form.fields["product"].queryset = products

    return render(
        request,
        "simulation/simulator.html",
        {
            "form": form,
            "has_products": products.exists(),
            "comparison": comparison,
            "mc_result": mc_result,
            "strategy_comparison": strategy_comparison,
            "chart_div": chart_div,
            "portfolio_impacts": portfolio_impacts,
            "disclaimer": SIMULATION_DISCLAIMER,
            "active_nav": "simulation",
        },
    )
