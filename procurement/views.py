from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from inventory.models import Product
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .models import PurchaseOrder
from .services import (
    ProcurementWorkflowError,
    approve_purchase_order,
    build_replenishment_plan,
    cancel_purchase_order,
    create_purchase_order,
    mark_po_sent,
    rank_suppliers_for_product,
    record_goods_receipt,
)


@login_required
def procurement_dashboard(request):
    """Display purchase orders and summary metrics scoped to the user's workspace."""
    workspace = get_user_workspace(request.user)
    status_filter = request.GET.get("status", "").strip()
    orders_qs = PurchaseOrder.objects.select_related("supplier", "product").filter(workspace=workspace)
    if status_filter:
        orders_qs = orders_qs.filter(status=status_filter)

    paginator = Paginator(orders_qs, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    base_qs = PurchaseOrder.objects.filter(workspace=workspace)
    summary = {
        "total": base_qs.count(),
        "draft": base_qs.filter(status=PurchaseOrder.STATUS_DRAFT).count(),
        "active": base_qs.filter(
            status__in=[
                PurchaseOrder.STATUS_APPROVED,
                PurchaseOrder.STATUS_SENT,
                PurchaseOrder.STATUS_PARTIALLY_RECEIVED,
            ]
        ).count(),
        "received": base_qs.filter(status=PurchaseOrder.STATUS_RECEIVED).count(),
    }

    return render(
        request,
        "procurement/po_list.html",
        {
            "orders": page_obj,
            "page_obj": page_obj,
            "summary": summary,
            "status_filter": status_filter,
            "status_choices": PurchaseOrder.STATUS_CHOICES,
            "active_nav": "procurement",
        },
    )


@login_required
def replenishment_planner(request):
    """Evaluate all SKUs in the user's workspace and display dynamic ROP, safety stock, EOQ."""
    workspace = get_user_workspace(request.user)
    plan = build_replenishment_plan(workspace=workspace)
    needs_count = sum(1 for r in plan if r.needs_replenishment)
    est_spend = sum(
        r.recommended_order_quantity * float(r.product.unit_price)
        for r in plan
        if r.needs_replenishment
    )
    return render(
        request,
        "procurement/planner.html",
        {
            "plan": plan,
            "needs_count": needs_count,
            "est_spend": est_spend,
            "active_nav": "replenishment",
        },
    )


@login_required
def po_create(request):
    """Create a draft purchase order inside the user's workspace."""
    workspace = get_user_workspace(request.user)
    products = Product.objects.select_related("supplier").filter(workspace=workspace).order_by("name")
    suppliers = Supplier.objects.filter(workspace=workspace).order_by("name")

    initial_product_id = request.GET.get("product")
    initial_qty = request.GET.get("qty", "50")
    selected_product = (
        products.filter(pk=initial_product_id).first()
        if initial_product_id and initial_product_id.isdigit()
        else None
    )
    ranked_suppliers = rank_suppliers_for_product(selected_product) if selected_product else []

    if request.method == "POST":
        product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=request.POST.get("product"))
        supplier = get_object_or_404(Supplier.objects.filter(workspace=workspace), pk=request.POST.get("supplier"))
        try:
            qty = int(request.POST.get("ordered_quantity", 0))
            po = create_purchase_order(
                product=product,
                supplier=supplier,
                ordered_quantity=qty,
                notes=request.POST.get("notes", "").strip(),
                created_by=request.user,
            )
            messages.success(request, f"Draft purchase order {po.po_number} created.")
            return redirect("procurement:detail", pk=po.pk)
        except (ValueError, ProcurementWorkflowError) as exc:
            messages.error(request, str(exc))

    return render(
        request,
        "procurement/po_form.html",
        {
            "products": products,
            "suppliers": suppliers,
            "selected_product": selected_product,
            "initial_qty": initial_qty,
            "ranked_suppliers": ranked_suppliers,
            "active_nav": "procurement",
        },
    )


@login_required
def po_detail(request, pk):
    """View PO lifecycle, approval actions, and partial goods receipts within workspace."""
    workspace = get_user_workspace(request.user)
    po = get_object_or_404(
        PurchaseOrder.objects.select_related("supplier", "product", "created_by", "approved_by").filter(
            workspace=workspace
        ),
        pk=pk,
    )
    receipts = po.receipts.select_related("received_by").all()
    return render(
        request,
        "procurement/po_detail.html",
        {
            "po": po,
            "receipts": receipts,
            "today_iso": timezone.localdate().isoformat(),
            "active_nav": "procurement",
        },
    )


@login_required
@require_POST
def po_approve(request, pk):
    workspace = get_user_workspace(request.user)
    po = get_object_or_404(PurchaseOrder.objects.filter(workspace=workspace), pk=pk)
    try:
        approve_purchase_order(po, request.user)
        messages.success(request, f"Purchase order {po.po_number} approved.")
    except ProcurementWorkflowError as exc:
        messages.error(request, str(exc))
    return redirect("procurement:detail", pk=po.pk)


@login_required
@require_POST
def po_mark_sent(request, pk):
    workspace = get_user_workspace(request.user)
    po = get_object_or_404(PurchaseOrder.objects.filter(workspace=workspace), pk=pk)
    try:
        mark_po_sent(po)
        messages.success(request, f"Purchase order {po.po_number} marked as sent to supplier.")
    except ProcurementWorkflowError as exc:
        messages.error(request, str(exc))
    return redirect("procurement:detail", pk=po.pk)


@login_required
@require_POST
def po_cancel(request, pk):
    workspace = get_user_workspace(request.user)
    po = get_object_or_404(PurchaseOrder.objects.filter(workspace=workspace), pk=pk)
    try:
        cancel_purchase_order(po, request.user)
        messages.warning(request, f"Purchase order {po.po_number} cancelled.")
    except ProcurementWorkflowError as exc:
        messages.error(request, str(exc))
    return redirect("procurement:detail", pk=po.pk)


@login_required
@require_POST
def po_receive(request, pk):
    workspace = get_user_workspace(request.user)
    po = get_object_or_404(PurchaseOrder.objects.filter(workspace=workspace), pk=pk)
    try:
        qty = int(request.POST.get("quantity_received", 0))
        rejected = int(request.POST.get("rejected_quantity", 0) or 0)
        ref = request.POST.get("receipt_reference", "").strip()
        notes = request.POST.get("notes", "").strip()
        receipt = record_goods_receipt(
            po=po,
            quantity_received=qty,
            rejected_quantity=rejected,
            receipt_reference=ref,
            notes=notes,
            user=request.user,
        )
        messages.success(
            request,
            f"Received {receipt.quantity_received} units (Ref: {receipt.receipt_reference}). Inventory updated.",
        )
    except (ValueError, ProcurementWorkflowError) as exc:
        messages.error(request, str(exc))
    return redirect("procurement:detail", pk=po.pk)
