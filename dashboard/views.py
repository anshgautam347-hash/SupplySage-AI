import csv

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.http import HttpResponse
from django.shortcuts import redirect, render

from inventory.models import Product
from logistics.models import Shipment
from procurement.models import PurchaseOrder
from risk_management.services import assess_all_products
from suppliers.services import get_all_supplier_performance
from workspaces.services import get_user_workspace

from .services import get_dashboard_context


def index(request):
    """Render public landing page for anonymous users, protected dashboard when signed in."""
    if not request.user.is_authenticated:
        return render(request, "dashboard/landing.html")

    workspace = get_user_workspace(request.user)
    context = get_dashboard_context(workspace=workspace)
    context["active_nav"] = "dashboard"
    return render(request, "dashboard/index.html", context)


@login_required
def reports_index(request):
    """Display downloadable operational CSV reports derived strictly from user workspace."""
    return render(request, "dashboard/reports.html", {"active_nav": "reports"})


@login_required
def export_report_csv(request, report_type):
    """Stream operational CSV reports scoped strictly to the authenticated user's workspace."""
    workspace = get_user_workspace(request.user)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="supplysage_{report_type}.csv"'
    writer = csv.writer(response)

    if report_type == "inventory-valuation":
        writer.writerow(["SKU", "Product", "Category", "Physical Stock", "Reserved", "Available", "In Transit", "Unit Cost", "Est. Stock Value"])
        for p in Product.objects.filter(workspace=workspace).order_by("sku"):
            writer.writerow([p.sku, p.name, p.category, p.current_stock, p.reserved_stock, p.available_stock, p.in_transit_stock, p.unit_price, p.stock_value])
    elif report_type == "high-risk-inventory":
        writer.writerow(["SKU", "Product", "Supplier", "Risk Level", "Stock", "Reorder Level", "Est. Days Cover", "Lead Time (d)", "Explanation"])
        for a in assess_all_products(workspace=workspace):
            if a.risk_level in ("High", "Medium"):
                writer.writerow([a.product.sku, a.product.name, a.product.supplier.name, a.risk_level, a.product.current_stock, a.product.reorder_level, a.days_of_inventory_remaining, a.product.supplier_lead_time_days, a.explanation])
    elif report_type == "supplier-performance":
        writer.writerow(["Supplier", "Location", "Configured Reliability (%)", "Total Orders", "On-Time Rate (%)", "Avg Delay (d)", "Fulfillment Rate (%)", "Late Deliveries", "Incomplete Deliveries"])
        for m in get_all_supplier_performance(workspace=workspace):
            writer.writerow([m.supplier.name, m.supplier.location, m.supplier.reliability_score, m.total_orders, m.on_time_delivery_rate, m.average_delivery_delay, m.fulfillment_rate, m.late_deliveries, m.incomplete_deliveries])
    elif report_type == "purchase-orders":
        writer.writerow(["PO Number", "Supplier", "SKU", "Product", "Ordered Qty", "Received Qty", "Outstanding", "Unit Cost", "Total Cost", "Status", "Expected Delivery"])
        for po in PurchaseOrder.objects.select_related("supplier", "product").filter(workspace=workspace):
            writer.writerow([po.po_number, po.supplier.name, po.product.sku, po.product.name, po.ordered_quantity, po.received_quantity, po.outstanding_quantity, po.unit_cost, po.total_cost, po.status, po.expected_delivery_date])
    elif report_type == "delayed-shipments":
        writer.writerow(["Reference", "PO Number", "Supplier", "Origin", "Destination", "Carrier", "Status", "Expected Arrival", "Delay (d)"])
        for s in Shipment.objects.select_related("supplier", "purchase_order").filter(workspace=workspace, status=Shipment.STATUS_DELAYED):
            writer.writerow([s.reference, s.purchase_order.po_number, s.supplier.name, s.origin, s.destination, s.carrier, s.status, s.expected_arrival_date, s.delay_days])
    else:
        return HttpResponse("Unknown report type.", status=404)

    return response


def register_view(request):
    """Allow new analysts/operators to create an account with an isolated workspace."""
    if request.user.is_authenticated:
        return redirect("dashboard:index")

    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            get_user_workspace(user)
            login(request, user)
            messages.success(request, f"Account '{user.username}' created with your private workspace.")
            return redirect("dashboard:index")
    else:
        form = UserCreationForm()

    for field in form.fields.values():
        field.widget.attrs.setdefault("class", "form-control")

    return render(request, "registration/register.html", {"form": form})
