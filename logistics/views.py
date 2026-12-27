from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from procurement.models import PurchaseOrder
from workspaces.services import get_user_workspace

from .models import Shipment
from .services import analyze_shipment_delay_impact, plan_route_options


@login_required
def logistics_dashboard(request):
    """Display active, delayed, and upcoming shipments scoped to the user's workspace."""
    workspace = get_user_workspace(request.user)
    status_filter = request.GET.get("status", "").strip()
    shipments_qs = Shipment.objects.select_related(
        "supplier", "purchase_order", "purchase_order__product"
    ).filter(workspace=workspace)
    if status_filter:
        shipments_qs = shipments_qs.filter(status=status_filter)

    shipments = list(shipments_qs)
    high_risk_shipments = []
    for s in shipments:
        if s.status in (Shipment.STATUS_DELAYED, Shipment.STATUS_IN_TRANSIT, Shipment.STATUS_DISPATCHED):
            impact = analyze_shipment_delay_impact(s)
            if impact.causes_stockout_risk:
                high_risk_shipments.append(impact)

    base_qs = Shipment.objects.filter(workspace=workspace)
    summary = {
        "total": base_qs.count(),
        "active": base_qs.filter(
            status__in=[
                Shipment.STATUS_DISPATCHED,
                Shipment.STATUS_IN_TRANSIT,
                Shipment.STATUS_OUT_FOR_DELIVERY,
            ]
        ).count(),
        "delayed": base_qs.filter(status=Shipment.STATUS_DELAYED).count(),
        "delivered": base_qs.filter(status=Shipment.STATUS_DELIVERED).count(),
    }

    return render(
        request,
        "logistics/shipment_list.html",
        {
            "shipments": shipments,
            "summary": summary,
            "high_risk_shipments": high_risk_shipments,
            "status_filter": status_filter,
            "status_choices": Shipment.STATUS_CHOICES,
            "active_nav": "logistics",
        },
    )


@login_required
def shipment_create(request):
    """Create a shipment linked to an existing purchase order inside user's workspace."""
    workspace = get_user_workspace(request.user)
    orders = (
        PurchaseOrder.objects.select_related("supplier", "product")
        .filter(workspace=workspace)
        .exclude(status=PurchaseOrder.STATUS_CANCELLED)
    )
    if request.method == "POST":
        po = get_object_or_404(PurchaseOrder.objects.filter(workspace=workspace), pk=request.POST.get("purchase_order"))
        ref = request.POST.get("reference", "").strip().upper()
        origin = request.POST.get("origin", "").strip() or po.supplier.location
        destination = request.POST.get("destination", "").strip() or "Primary Warehouse"
        carrier = request.POST.get("carrier", "").strip()
        expected = request.POST.get("expected_arrival_date") or (
            po.expected_delivery_date.isoformat() if po.expected_delivery_date else timezone.localdate().isoformat()
        )
        if not ref:
            messages.error(request, "Shipment reference is required.")
        elif Shipment.objects.filter(reference=ref).exists():
            messages.error(request, f"Shipment reference '{ref}' already exists.")
        else:
            shipment = Shipment.objects.create(
                workspace=workspace,
                reference=ref,
                purchase_order=po,
                supplier=po.supplier,
                origin=origin,
                destination=destination,
                carrier=carrier,
                expected_arrival_date=expected,
                status=Shipment.STATUS_PLANNED,
                notes=request.POST.get("notes", "").strip(),
            )
            messages.success(request, f"Shipment {shipment.reference} created.")
            return redirect("logistics:detail", pk=shipment.pk)

    return render(
        request,
        "logistics/shipment_form.html",
        {"orders": orders, "active_nav": "logistics"},
    )


@login_required
def shipment_detail(request, pk):
    """View shipment timeline, delay impact analysis, and route planning options."""
    workspace = get_user_workspace(request.user)
    shipment = get_object_or_404(
        Shipment.objects.select_related("supplier", "purchase_order", "purchase_order__product").filter(
            workspace=workspace
        ),
        pk=pk,
    )
    impact = analyze_shipment_delay_impact(shipment)
    routes = plan_route_options(shipment.origin, shipment.destination)
    return render(
        request,
        "logistics/shipment_detail.html",
        {
            "shipment": shipment,
            "impact": impact,
            "routes": routes,
            "status_choices": Shipment.STATUS_CHOICES,
            "active_nav": "logistics",
        },
    )


@login_required
@require_POST
def shipment_update_status(request, pk):
    workspace = get_user_workspace(request.user)
    shipment = get_object_or_404(Shipment.objects.filter(workspace=workspace), pk=pk)
    new_status = request.POST.get("status", "")
    valid_statuses = {code for code, _ in Shipment.STATUS_CHOICES}
    if new_status in valid_statuses:
        shipment.status = new_status
        delay_val = request.POST.get("delay_days")
        if delay_val is not None and delay_val.lstrip("-").isdigit():
            shipment.delay_days = max(0, int(delay_val))
        route_val = request.POST.get("selected_route", "").strip()
        if route_val:
            shipment.selected_route = route_val
        if new_status == Shipment.STATUS_DELIVERED and not shipment.actual_arrival_date:
            shipment.actual_arrival_date = timezone.localdate()
        shipment.save()
        messages.success(request, f"Shipment {shipment.reference} updated to {shipment.get_status_display()}.")

        if new_status == Shipment.STATUS_DELAYED:
            try:
                from alerts.services import create_alert_with_dedupe

                impact = analyze_shipment_delay_impact(shipment)
                create_alert_with_dedupe(
                    workspace=workspace,
                    title=f"Delayed Shipment: {shipment.reference} ({impact.product_sku})",
                    alert_type="SHIPMENT_DELAY",
                    severity="HIGH" if impact.causes_stockout_risk else "MEDIUM",
                    dedupe_key=f"shipment_delay:{shipment.id}",
                    description=(
                        f"Shipment {shipment.reference} from {shipment.supplier.name} is delayed "
                        f"by {shipment.delay_days} day(s). {impact.recommended_action}"
                    ),
                    recommended_action=impact.recommended_action,
                    product=shipment.purchase_order.product,
                    supplier=shipment.supplier,
                    supporting_metrics={
                        "delay_days": shipment.delay_days,
                        "estimated_shortage_units": impact.estimated_shortage_units,
                        "days_until_arrival": impact.days_until_arrival,
                    },
                )
            except Exception:
                pass
    return redirect("logistics:detail", pk=shipment.pk)
