from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render

from risk_management.services import assess_product_risk
from suppliers.models import Supplier

from .forms import ProductForm
from .models import InventoryActivity, Product


def product_list(request):
    """Display inventory catalog with search and category/status/supplier filters."""
    query = request.GET.get("q", "").strip()
    category = request.GET.get("category", "").strip()
    status = request.GET.get("status", "").strip()
    supplier_id = request.GET.get("supplier", "").strip()

    products = Product.objects.select_related("supplier").all()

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

    categories = (
        Product.objects.values_list("category", flat=True)
        .distinct()
        .order_by("category")
    )
    suppliers = Supplier.objects.order_by("name")

    return render(
        request,
        "inventory/product_list.html",
        {
            "products": products,
            "categories": categories,
            "suppliers": suppliers,
            "query": query,
            "selected_category": category,
            "selected_status": status,
            "selected_supplier": supplier_id,
            "active_nav": "inventory",
        },
    )


def product_detail(request, pk):
    """Display product specifications, risk assessment, and recent stock activity."""
    product = get_object_or_404(Product.objects.select_related("supplier"), pk=pk)
    risk = assess_product_risk(product)
    activities = product.activities.select_related("performed_by")[:10]
    demand_count = product.demand_records.count()

    return render(
        request,
        "inventory/product_detail.html",
        {
            "product": product,
            "risk": risk,
            "activities": activities,
            "demand_count": demand_count,
            "active_nav": "inventory",
        },
    )


@login_required
def product_create(request):
    """Create a new product and record initial inventory activity."""
    if request.method == "POST":
        form = ProductForm(request.POST)
        if form.is_valid():
            product = form.save()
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
        form = ProductForm()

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
    """Update an existing product and log stock adjustments."""
    product = get_object_or_404(Product, pk=pk)
    previous_stock = product.current_stock
    if request.method == "POST":
        form = ProductForm(request.POST, instance=product)
        if form.is_valid():
            updated = form.save()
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
        form = ProductForm(instance=product)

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
    """Delete a product after explicit POST confirmation."""
    product = get_object_or_404(Product, pk=pk)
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
