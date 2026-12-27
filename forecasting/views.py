import csv
import io
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from inventory.models import InventoryActivity, Product
from workspaces.services import get_user_workspace

from .evaluation import evaluate_product_forecasts
from .forms import DemandRecordForm
from .models import DemandRecord
from .services import (
    build_forecast_plotly_chart,
    generate_demand_forecast,
    load_sample_demand_for_product,
)


@login_required
def forecast_overview(request):
    """Display interactive demand forecasting view scoped strictly to the user's workspace."""
    workspace = get_user_workspace(request.user)
    products = Product.objects.select_related("supplier").filter(workspace=workspace).order_by("name")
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
    demand_form.fields["product"].queryset = products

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
    """Log or update a historical daily demand observation strictly within user's workspace."""
    workspace = get_user_workspace(request.user)
    product_id = request.POST.get("product")
    date_val = request.POST.get("date")

    product = (
        get_object_or_404(Product.objects.filter(workspace=workspace), pk=product_id)
        if product_id and product_id.isdigit()
        else None
    )
    existing = None
    if product and date_val:
        existing = DemandRecord.objects.filter(product=product, date=date_val).first()

    form = DemandRecordForm(request.POST, instance=existing)
    form.fields["product"].queryset = Product.objects.filter(workspace=workspace)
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
    """Load 30 days of sample historical demand for a product inside user's workspace."""
    workspace = get_user_workspace(request.user)
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=product_id)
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


@login_required
@require_POST
def import_demand_csv(request):
    """Import historical daily demand records scoped strictly to user's workspace."""
    workspace = get_user_workspace(request.user)
    upload = request.FILES.get("csv_file")
    if not upload:
        messages.error(request, "Please select a CSV file with columns: sku,date,units_demanded.")
        return redirect("forecasting:overview")

    try:
        decoded = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        messages.error(request, "CSV file must be UTF-8 encoded text.")
        return redirect("forecasting:overview")

    reader = csv.DictReader(io.StringIO(decoded))
    required_cols = {"sku", "date", "units_demanded"}
    if not reader.fieldnames or not required_cols.issubset({c.strip().lower() for c in reader.fieldnames}):
        messages.error(request, "CSV header must contain: sku, date, units_demanded.")
        return redirect("forecasting:overview")

    products_by_sku = {p.sku.upper(): p for p in Product.objects.filter(workspace=workspace)}
    created_count = 0
    updated_count = 0
    errors = []

    for row_num, raw_row in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
        sku = row.get("sku", "").upper()
        date_str = row.get("date", "")
        units_str = row.get("units_demanded", "")

        product = products_by_sku.get(sku)
        if not product:
            errors.append(f"Row {row_num}: unknown SKU '{sku}' in your workspace")
            continue
        try:
            rec_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            errors.append(f"Row {row_num}: invalid date '{date_str}' (expected YYYY-MM-DD)")
            continue
        try:
            units = int(units_str)
            if units < 0:
                raise ValueError("negative")
        except ValueError:
            errors.append(f"Row {row_num}: invalid units_demanded '{units_str}'")
            continue

        _, created = DemandRecord.objects.update_or_create(
            product=product,
            date=rec_date,
            defaults={"units_demanded": units, "is_demo": False},
        )
        if created:
            created_count += 1
        else:
            updated_count += 1

    msg = f"CSV import finished: {created_count} created, {updated_count} updated."
    if errors:
        preview = "; ".join(errors[:5])
        suffix = f" (+{len(errors) - 5} more)" if len(errors) > 5 else ""
        messages.warning(request, f"{msg} Skipped {len(errors)} invalid row(s): {preview}{suffix}")
    else:
        messages.success(request, msg)
    return redirect("forecasting:overview")
