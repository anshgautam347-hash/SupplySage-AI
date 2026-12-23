from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from inventory.models import InventoryActivity, Product

from .evaluation import evaluate_product_forecasts
from .forms import DemandRecordForm
from .models import DemandRecord
from .services import (
    build_forecast_plotly_chart,
    generate_demand_forecast,
    load_sample_demand_for_product,
)


def forecast_overview(request):
    """Display interactive demand forecasting view for a selected product."""
    products = Product.objects.select_related("supplier").order_by("name")
    selected_product = None
    forecast = None
    evaluation = None
    chart_div = None
    recent_records = []
    forecast_rows = []

    product_id = request.GET.get("product")
    model_mode = request.GET.get("model", "auto")
    prefer_ml = model_mode != "moving_average"

    if products.exists():
        if product_id and product_id.isdigit():
            selected_product = products.filter(pk=int(product_id)).first()
        if selected_product is None:
            # Prefer a product that already has demand history so initial load shows a chart
            selected_product = (
                products.filter(demand_records__isnull=False).distinct().first()
                or products.first()
            )

        forecast = generate_demand_forecast(
            selected_product,
            horizon_days=7,
            window_days=7,
            prefer_ml=prefer_ml,
        )
        evaluation = evaluate_product_forecasts(selected_product)
        chart_div = build_forecast_plotly_chart(forecast)
        recent_records = DemandRecord.objects.filter(product=selected_product).order_by("-date")[:10]
        if forecast.has_sufficient_data:
            forecast_rows = list(
                zip(
                    forecast.forecast_dates,
                    forecast.forecast_values,
                    forecast.baseline_forecast_values,
                )
            )

    demand_form = DemandRecordForm(
        initial={"product": selected_product.pk if selected_product else None}
    )

    return render(
        request,
        "forecasting/forecast_overview.html",
        {
            "products": products,
            "selected_product": selected_product,
            "forecast": forecast,
            "forecast_rows": forecast_rows,
            "evaluation": evaluation,
            "chart_div": chart_div,
            "recent_records": recent_records,
            "model_mode": model_mode,
            "demand_form": demand_form,
            "active_nav": "forecasting",
        },
    )


@login_required
@require_POST
def add_demand_record(request):
    """Log or update a historical daily demand observation."""
    product_id = request.POST.get("product")
    date_val = request.POST.get("date")
    units_val = request.POST.get("units_demanded")

    product = get_object_or_404(Product, pk=product_id) if product_id and product_id.isdigit() else None
    existing = None
    if product and date_val:
        existing = DemandRecord.objects.filter(product=product, date=date_val).first()

    form = DemandRecordForm(request.POST, instance=existing)
    if form.is_valid():
        record = form.save()
        InventoryActivity.objects.create(
            product=record.product,
            action=InventoryActivity.ACTION_DEMAND_LOGGED,
            quantity_delta=0,
            stock_after=record.product.current_stock,
            notes=f"Demand of {record.units_demanded} units logged for {record.date}.",
            performed_by=request.user,
        )
        messages.success(
            request,
            f"Saved demand record ({record.units_demanded} units on {record.date}) for {record.product.sku}.",
        )
        return redirect(f"/forecasting/?product={record.product.pk}")

    messages.error(request, f"Could not save demand record: {form.errors.as_text()}")
    if product:
        return redirect(f"/forecasting/?product={product.pk}")
    return redirect("forecasting:overview")


@login_required
@require_POST
def load_sample_demand(request, product_id):
    """Load 30 days of sample historical demand for the selected product."""
    product = get_object_or_404(Product, pk=product_id)
    created = load_sample_demand_for_product(product, days=30)
    if created > 0:
        messages.success(
            request,
            f"Loaded {created} demonstration daily demand record(s) for {product.name}.",
        )
    else:
        messages.info(
            request,
            f"Sample demand history already exists for {product.name}.",
        )
    return redirect(f"/forecasting/?product={product.pk}")
