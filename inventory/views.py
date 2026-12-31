import base64

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from risk_management.services import assess_product_risk
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .forms import ProductForm
from .importers import (
    EXPECTED_COLUMNS,
    build_template_csv,
    build_template_xlsx,
    commit_inventory_import,
    parse_and_validate_bytes,
    seed_sample_workspace_data,
)
from .models import InventoryActivity, InventoryImportJob, InventoryMovement, Product

SORT_OPTIONS = {
    "name": "name",
    "name_desc": "-name",
    "sku": "sku",
    "stock_asc": "current_stock",
    "stock_desc": "-current_stock",
    "category": "category",
    "price_desc": "-unit_price",
}


@login_required
def product_list(request):
    """Display paginated inventory catalog scoped strictly to the user's workspace."""
    workspace = get_user_workspace(request.user)
    query = request.GET.get("q", "").strip()
    category = request.GET.get("category", "").strip()
    status = request.GET.get("status", "").strip()
    supplier_id = request.GET.get("supplier", "").strip()
    sort_key = request.GET.get("sort", "name").strip()

    products = Product.objects.select_related("supplier").filter(workspace=workspace)

    if query:
        products = products.filter(
            Q(name__icontains=query)
            | Q(sku__icontains=query)
            | Q(category__icontains=query)
            | Q(supplier__name__icontains=query)
        )
    if category:
        products = products.filter(category=category)
    if supplier_id.isdigit():
        products = products.filter(supplier_id=int(supplier_id))
    if status == "out":
        products = products.filter(current_stock=0)
    elif status == "low":
        products = products.filter(current_stock__gt=0, current_stock__lte=F("reorder_level"))
    elif status == "healthy":
        products = products.filter(current_stock__gt=F("reorder_level"))

    order_by = SORT_OPTIONS.get(sort_key, "name")
    products = products.order_by(order_by)

    summary = products.aggregate(
        total_units=Sum("current_stock"),
        total_value=Sum(
            ExpressionWrapper(
                F("current_stock") * F("unit_price"),
                output_field=DecimalField(max_digits=16, decimal_places=2),
            )
        ),
    )
    total_count = products.count()
    low_count = products.filter(current_stock__gt=0, current_stock__lte=F("reorder_level")).count()
    out_count = products.filter(current_stock=0).count()

    paginator = Paginator(products, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)
    base_querystring = query_params.urlencode()

    categories = (
        Product.objects.filter(workspace=workspace)
        .values_list("category", flat=True)
        .distinct()
        .order_by("category")
    )
    suppliers = Supplier.objects.filter(workspace=workspace).order_by("name")

    return render(
        request,
        "inventory/product_list.html",
        {
            "products": page_obj,
            "page_obj": page_obj,
            "total_count": total_count,
            "summary": {
                "total_units": summary["total_units"] or 0,
                "total_value": summary["total_value"] or 0,
                "low_count": low_count,
                "out_count": out_count,
            },
            "categories": categories,
            "suppliers": suppliers,
            "query": query,
            "selected_category": category,
            "selected_status": status,
            "selected_supplier": supplier_id,
            "selected_sort": sort_key if sort_key in SORT_OPTIONS else "name",
            "base_querystring": base_querystring,
            "active_nav": "inventory",
        },
    )


@login_required
def product_detail(request, pk):
    """Display product specifications, risk assessment, and recent stock activity."""
    workspace = get_user_workspace(request.user)
    product = get_object_or_404(
        Product.objects.select_related("supplier").filter(workspace=workspace),
        pk=pk,
    )
    risk = assess_product_risk(product)
    activities = product.activities.select_related("performed_by")[:10]
    movements = product.movements.select_related("performed_by")[:15]
    demand_count = product.demand_records.count()

    return render(
        request,
        "inventory/product_detail.html",
        {
            "product": product,
            "risk": risk,
            "activities": activities,
            "movements": movements,
            "demand_count": demand_count,
            "active_nav": "inventory",
        },
    )


@login_required
def product_create(request):
    """Create a new product inside the authenticated user's workspace."""
    workspace = get_user_workspace(request.user)
    if request.method == "POST":
        form = ProductForm(request.POST, workspace=workspace)
        if form.is_valid():
            product = form.save(commit=False)
            product.workspace = workspace
            product.save()
            InventoryActivity.objects.create(
                product=product,
                action=InventoryActivity.ACTION_CREATED,
                quantity_delta=product.current_stock,
                stock_after=product.current_stock,
                notes=f"Initial stock set to {product.current_stock} units.",
                performed_by=request.user,
            )
            messages.success(request, f"Product '{product.name}' ({product.sku}) created.")
            return redirect("inventory:detail", pk=product.pk)
    else:
        form = ProductForm(workspace=workspace)

    return render(
        request,
        "inventory/product_form.html",
        {
            "form": form,
            "is_edit": False,
            "active_nav": "inventory",
        },
    )


@login_required
def product_update(request, pk):
    """Update an existing product strictly within the user's workspace."""
    workspace = get_user_workspace(request.user)
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=pk)
    previous_stock = product.current_stock
    if request.method == "POST":
        form = ProductForm(request.POST, instance=product, workspace=workspace)
        if form.is_valid():
            updated = form.save(commit=False)
            updated.workspace = workspace
            updated.save()
            delta = updated.current_stock - previous_stock
            action = (
                InventoryActivity.ACTION_STOCK_ADJUSTED
                if delta != 0
                else InventoryActivity.ACTION_UPDATED
            )
            notes = (
                f"Stock adjusted by {delta:+d} units."
                if delta != 0
                else "Product metadata updated."
            )
            InventoryActivity.objects.create(
                product=updated,
                action=action,
                quantity_delta=delta,
                stock_after=updated.current_stock,
                notes=notes,
                performed_by=request.user,
            )
            messages.success(request, f"Product '{updated.name}' updated.")
            return redirect("inventory:detail", pk=updated.pk)
    else:
        form = ProductForm(instance=product, workspace=workspace)

    return render(
        request,
        "inventory/product_form.html",
        {
            "form": form,
            "product": product,
            "is_edit": True,
            "active_nav": "inventory",
        },
    )


@login_required
def product_delete(request, pk):
    """Delete a product strictly within the user's workspace after confirmation."""
    workspace = get_user_workspace(request.user)
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=pk)
    if request.method == "POST":
        name = f"{product.name} ({product.sku})"
        product.delete()
        messages.success(request, f"Product '{name}' deleted.")
        return redirect("inventory:list")

    return render(
        request,
        "inventory/product_confirm_delete.html",
        {
            "product": product,
            "active_nav": "inventory",
        },
    )


@login_required
@require_POST
def product_stock_operation(request, pk):
    """Atomic stock-in, stock-out, adjustment, reserve, or release operation."""
    workspace = get_user_workspace(request.user)
    op = request.POST.get("operation", "").strip()
    reason = request.POST.get("reason", "").strip()
    try:
        qty = int(request.POST.get("quantity", "0"))
    except ValueError:
        messages.error(request, "Quantity must be a valid integer.")
        return redirect("inventory:detail", pk=pk)

    if qty <= 0:
        messages.error(request, "Quantity must be greater than 0.")
        return redirect("inventory:detail", pk=pk)

    with transaction.atomic():
        product = get_object_or_404(
            Product.objects.select_for_update().filter(workspace=workspace),
            pk=pk,
        )
        if op == "stock_in":
            product.current_stock += qty
            delta = qty
            m_type = InventoryMovement.TYPE_RECEIVED
            note = reason or f"Stock-in (+{qty} units)"
        elif op == "stock_out":
            if qty > product.available_stock:
                messages.error(
                    request,
                    f"Cannot issue {qty} units; only {product.available_stock} unreserved unit(s) available.",
                )
                return redirect("inventory:detail", pk=pk)
            product.current_stock -= qty
            delta = -qty
            m_type = InventoryMovement.TYPE_ISSUED
            note = reason or f"Stock-out (-{qty} units)"
        elif op == "adjust_up":
            product.current_stock += qty
            delta = qty
            m_type = InventoryMovement.TYPE_ADJUSTED
            note = reason or f"Positive adjustment (+{qty} units)"
        elif op == "adjust_down":
            if qty > product.available_stock:
                messages.error(
                    request,
                    f"Cannot adjust down by {qty}; only {product.available_stock} unreserved unit(s) available.",
                )
                return redirect("inventory:detail", pk=pk)
            product.current_stock -= qty
            delta = -qty
            m_type = InventoryMovement.TYPE_ADJUSTED
            note = reason or f"Negative adjustment (-{qty} units)"
        elif op == "reserve":
            if qty > product.available_stock:
                messages.error(
                    request,
                    f"Cannot reserve {qty} units; only {product.available_stock} unit(s) available.",
                )
                return redirect("inventory:detail", pk=pk)
            product.reserved_stock += qty
            delta = 0
            m_type = InventoryMovement.TYPE_RESERVED
            note = reason or f"Reserved {qty} unit(s)"
        elif op == "release":
            if qty > product.reserved_stock:
                messages.error(
                    request,
                    f"Cannot release {qty} units; only {product.reserved_stock} unit(s) reserved.",
                )
                return redirect("inventory:detail", pk=pk)
            product.reserved_stock -= qty
            delta = 0
            m_type = InventoryMovement.TYPE_RELEASED
            note = reason or f"Released {qty} reserved unit(s)"
        else:
            messages.error(request, "Unsupported stock operation.")
            return redirect("inventory:detail", pk=pk)

        product.save(update_fields=["current_stock", "reserved_stock", "updated_at"])
        InventoryMovement.objects.create(
            product=product,
            movement_type=m_type,
            quantity=delta if delta != 0 else qty,
            physical_stock_after=product.current_stock,
            reason=note[:255],
            performed_by=request.user,
        )
        InventoryActivity.objects.create(
            product=product,
            action=InventoryActivity.ACTION_STOCK_ADJUSTED,
            quantity_delta=delta,
            stock_after=product.current_stock,
            notes=note[:255],
            performed_by=request.user,
        )
        messages.success(request, f"Inventory updated: {note}.")
    return redirect("inventory:detail", pk=pk)


@login_required
def inventory_onboarding(request):
    """Guided onboarding for new workspaces: upload file, add manually, or load sample data."""
    workspace = get_user_workspace(request.user)
    if request.method == "POST" and request.POST.get("action") == "load_sample":
        counts = seed_sample_workspace_data(workspace, request.user)
        messages.success(
            request,
            f"Loaded sample workspace dataset: {counts['suppliers_created']} supplier(s), "
            f"{counts['products_created']} product(s), {counts['demand_records_created']} demand record(s).",
        )
        return redirect("dashboard:index")

    return render(
        request,
        "inventory/onboarding.html",
        {
            "workspace": workspace,
            "product_count": Product.objects.filter(workspace=workspace).count(),
            "supplier_count": Supplier.objects.filter(workspace=workspace).count(),
            "active_nav": "inventory",
        },
    )


@login_required
def inventory_import(request):
    """Upload, preview, and commit bulk inventory imports scoped to user's workspace."""
    workspace = get_user_workspace(request.user)
    preview = None
    encoded_payload = ""
    payload_format = ""

    if request.method == "POST":
        stage = request.POST.get("stage", "preview")
        duplicate_mode = request.POST.get("duplicate_mode", InventoryImportJob.MODE_SKIP)

        if stage == "commit":
            encoded_payload = request.POST.get("encoded_payload", "")
            payload_format = request.POST.get("payload_format", "")
            file_name = request.POST.get("file_name", "import.csv")
            try:
                raw_bytes = base64.b64decode(encoded_payload.encode("ascii"))
            except Exception:
                messages.error(request, "Import session payload expired or invalid. Please re-upload.")
                return redirect("inventory:import")

            preview = parse_and_validate_bytes(
                file_name=file_name,
                raw_bytes=raw_bytes,
                workspace=workspace,
                duplicate_mode=duplicate_mode,
                payload_format=payload_format,
            )
            if preview.fatal_error:
                messages.error(request, preview.fatal_error)
            else:
                job = commit_inventory_import(preview=preview, workspace=workspace, user=request.user)
                sup_msg = ""
                if getattr(job, "suppliers_created", 0) or getattr(job, "suppliers_updated", 0):
                    sup_msg = (
                        f" Suppliers synced: {job.suppliers_created} created, "
                        f"{job.suppliers_updated} updated."
                    )
                messages.success(
                    request,
                    f"Import complete ({job.file_name}): {job.created_count} created, "
                    f"{job.updated_count} updated, {job.skipped_count} skipped, "
                    f"{job.failed_count} failed.{sup_msg}",
                )
                return redirect("inventory:import")
        else:
            upload = request.FILES.get("import_file")
            if not upload:
                messages.error(request, "Please select a file to upload.")
            else:
                raw_bytes = upload.read()
                preview = parse_and_validate_bytes(
                    file_name=upload.name,
                    raw_bytes=raw_bytes,
                    workspace=workspace,
                    duplicate_mode=duplicate_mode,
                )
                if preview.fatal_error:
                    messages.error(request, preview.fatal_error)
                elif preview.extracted_rows_json:
                    encoded_payload = base64.b64encode(preview.extracted_rows_json).decode("ascii")
                    payload_format = "json"
                else:
                    encoded_payload = base64.b64encode(raw_bytes).decode("ascii")

    history = InventoryImportJob.objects.filter(workspace=workspace).select_related("uploaded_by")[:15]
    return render(
        request,
        "inventory/import_inventory.html",
        {
            "expected_columns": EXPECTED_COLUMNS,
            "preview": preview,
            "encoded_payload": encoded_payload,
            "payload_format": payload_format,
            "history": history,
            "active_nav": "inventory",
        },
    )


@login_required
def download_import_template(request, fmt):
    if fmt == "xlsx":
        content = build_template_xlsx()
        resp = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = 'attachment; filename="supplysage_inventory_template.xlsx"'
        return resp

    resp = HttpResponse(build_template_csv(), content_type="text/csv")
    resp["Content-Disposition"] = 'attachment; filename="supplysage_inventory_template.csv"'
    return resp


@login_required
def download_import_error_report(request, job_id):
    workspace = get_user_workspace(request.user)
    job = get_object_or_404(InventoryImportJob.objects.filter(workspace=workspace), pk=job_id)
    resp = HttpResponse(job.error_report_csv or "row,sku,error\n", content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="import_errors_{job.pk}.csv"'
    return resp
