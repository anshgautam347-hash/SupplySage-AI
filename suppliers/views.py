from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Avg, Count, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render

from .forms import SupplierForm
from .models import Supplier
from .services import get_all_supplier_performance

SUPPLIER_SORT_OPTIONS = {
    "name": "name",
    "reliability_desc": "-reliability_score",
    "reliability_asc": "reliability_score",
    "lead_asc": "average_delivery_time",
    "lead_desc": "-average_delivery_time",
    "products_desc": "-product_count",
}


def supplier_list(request):
    """Display paginated searchable list of suppliers with sorting and reliability tiers."""
    query = request.GET.get("q", "").strip()
    tier = request.GET.get("tier", "").strip()
    sort_key = request.GET.get("sort", "name").strip()

    suppliers = Supplier.objects.annotate(product_count=Count("products"))
    if query:
        suppliers = suppliers.filter(
            Q(name__icontains=query)
            | Q(contact_person__icontains=query)
            | Q(location__icontains=query)
            | Q(email__icontains=query)
        )
    if tier == "high":
        suppliers = suppliers.filter(reliability_score__gte=90)
    elif tier == "moderate":
        suppliers = suppliers.filter(reliability_score__gte=75, reliability_score__lt=90)
    elif tier == "watch":
        suppliers = suppliers.filter(reliability_score__lt=75)

    order_by = SUPPLIER_SORT_OPTIONS.get(sort_key, "name")
    suppliers = suppliers.order_by(order_by)

    stats = suppliers.aggregate(
        avg_reliability=Avg("reliability_score"),
        avg_lead=Avg("average_delivery_time"),
    )
    total_count = suppliers.count()
    watch_count = suppliers.filter(reliability_score__lt=75).count()

    paginator = Paginator(suppliers, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)
    base_querystring = query_params.urlencode()

    return render(
        request,
        "suppliers/supplier_list.html",
        {
            "suppliers": page_obj,
            "page_obj": page_obj,
            "total_count": total_count,
            "summary": {
                "avg_reliability": stats["avg_reliability"] or 0,
                "avg_lead": stats["avg_lead"] or 0,
                "watch_count": watch_count,
            },
            "query": query,
            "tier": tier,
            "selected_sort": sort_key if sort_key in SUPPLIER_SORT_OPTIONS else "name",
            "base_querystring": base_querystring,
            "active_nav": "suppliers",
        },
    )


def supplier_performance(request):
    """Display measured historical supplier delivery performance and comparison."""
    metrics = get_all_supplier_performance()
    return render(
        request,
        "suppliers/supplier_performance.html",
        {
            "metrics": metrics,
            "active_nav": "supplier_performance",
        },
    )


def supplier_detail(request, pk):
    """Display supplier profile and linked inventory products."""
    supplier = get_object_or_404(Supplier, pk=pk)
    products = supplier.products.all().order_by("name")
    return render(
        request,
        "suppliers/supplier_detail.html",
        {
            "supplier": supplier,
            "products": products,
            "active_nav": "suppliers",
        },
    )


@login_required
def supplier_create(request):
    """Create a new supplier record."""
    if request.method == "POST":
        form = SupplierForm(request.POST)
        if form.is_valid():
            supplier = form.save()
            messages.success(request, f"Supplier '{supplier.name}' added successfully.")
            return redirect("suppliers:detail", pk=supplier.pk)
    else:
        form = SupplierForm()
    return render(
        request,
        "suppliers/supplier_form.html",
        {
            "form": form,
            "is_edit": False,
            "active_nav": "suppliers",
        },
    )


@login_required
def supplier_update(request, pk):
    """Update an existing supplier record."""
    supplier = get_object_or_404(Supplier, pk=pk)
    if request.method == "POST":
        form = SupplierForm(request.POST, instance=supplier)
        if form.is_valid():
            form.save()
            messages.success(request, f"Supplier '{supplier.name}' updated successfully.")
            return redirect("suppliers:detail", pk=supplier.pk)
    else:
        form = SupplierForm(instance=supplier)
    return render(
        request,
        "suppliers/supplier_form.html",
        {
            "form": form,
            "supplier": supplier,
            "is_edit": True,
            "active_nav": "suppliers",
        },
    )


@login_required
def supplier_delete(request, pk):
    """Delete a supplier after confirmation, guarding against linked products."""
    supplier = get_object_or_404(Supplier, pk=pk)
    linked_products = supplier.products.all()
    if request.method == "POST":
        try:
            name = supplier.name
            supplier.delete()
            messages.success(request, f"Supplier '{name}' deleted.")
            return redirect("suppliers:list")
        except ProtectedError:
            messages.error(
                request,
                "Cannot delete this supplier while inventory products are still assigned to it. "
                "Reassign or delete the linked products first.",
            )
            return redirect("suppliers:detail", pk=supplier.pk)
    return render(
        request,
        "suppliers/supplier_confirm_delete.html",
        {
            "supplier": supplier,
            "linked_products": linked_products,
            "active_nav": "suppliers",
        },
    )
