from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render

from .forms import SupplierForm
from .models import Supplier


def supplier_list(request):
    """Display searchable list of suppliers and delivery reliability metrics."""
    query = request.GET.get("q", "").strip()
    tier = request.GET.get("tier", "").strip()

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

    return render(
        request,
        "suppliers/supplier_list.html",
        {
            "suppliers": suppliers,
            "query": query,
            "tier": tier,
            "active_nav": "suppliers",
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
