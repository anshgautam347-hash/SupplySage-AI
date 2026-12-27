"""
Procurement optimization, supplier ranking, purchase order lifecycle,
and transactional partial goods receipt services.
"""
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional

from django.db import transaction
from django.utils import timezone

from inventory.models import InventoryActivity, InventoryMovement, Product
from inventory.optimization import (
    InventoryOptimizationResult,
    calculate_inventory_optimization,
)
from suppliers.models import Supplier, SupplierDeliveryRecord
from suppliers.services import calculate_supplier_performance

from .models import GoodsReceipt, PurchaseOrder


class ProcurementWorkflowError(ValueError):
    """Raised when an invalid purchase order or goods receipt transition is attempted."""


@dataclass
class RankedSupplierOption:
    """Transparent comparison row for an eligible supplier."""

    supplier: Supplier
    is_current_supplier: bool
    unit_cost: float
    estimated_lead_time_days: int
    data_source: str  # "measured_history" or "configured_supplier_info"
    on_time_rate: Optional[float]
    fulfillment_rate: Optional[float]
    configured_reliability: float
    composite_score: float
    rationale: str


def generate_po_number() -> str:
    today = timezone.localdate().strftime("%Y%m%d")
    suffix = uuid.uuid4().hex[:6].upper()
    return f"PO-{today}-{suffix}"


def rank_suppliers_for_product(product: Product) -> List[RankedSupplierOption]:
    """
    Rank eligible suppliers within the product's workspace transparently using lead time,
    measured delivery history (when available), or clearly labelled configured supplier info.
    """
    qs = Supplier.objects.prefetch_related("delivery_records").all()
    if product.workspace_id is not None:
        qs = qs.filter(workspace_id=product.workspace_id)
    suppliers = list(qs)
    options: List[RankedSupplierOption] = []

    for supplier in suppliers:
        perf = calculate_supplier_performance(supplier, list(supplier.delivery_records.all()))
        is_current = supplier.id == product.supplier_id
        lead_time = (
            product.supplier_lead_time_days if is_current else supplier.average_delivery_time
        )
        # No separate per-supplier pricing table exists; use product.unit_price strictly
        unit_cost = float(product.unit_price)

        if perf.has_historical_deliveries and perf.on_time_delivery_rate is not None:
            data_source = "measured_history"
            reliability_component = (
                0.65 * perf.on_time_delivery_rate
                + 0.35 * (perf.fulfillment_rate if perf.fulfillment_rate is not None else 0.0)
            )
            reason = (
                f"Measured from {perf.total_orders} delivery record(s): "
                f"{perf.on_time_delivery_rate:.1f}% on-time, "
                f"{perf.fulfillment_rate:.1f}% fulfillment, {lead_time}d lead time."
            )
        else:
            data_source = "configured_supplier_info"
            reliability_component = float(supplier.reliability_score)
            reason = (
                f"Based on configured supplier info (no historical deliveries): "
                f"{supplier.reliability_score}% reliability, {lead_time}d lead time."
            )

        lead_score = max(0.0, 100.0 - lead_time * 2.5)
        composite = round(0.70 * reliability_component + 0.30 * lead_score, 1)

        options.append(
            RankedSupplierOption(
                supplier=supplier,
                is_current_supplier=is_current,
                unit_cost=unit_cost,
                estimated_lead_time_days=lead_time,
                data_source=data_source,
                on_time_rate=perf.on_time_delivery_rate,
                fulfillment_rate=perf.fulfillment_rate,
                configured_reliability=float(supplier.reliability_score),
                composite_score=composite,
                rationale=reason,
            )
        )

    options.sort(key=lambda o: (-o.composite_score, o.estimated_lead_time_days))
    return options


@transaction.atomic
def create_purchase_order(
    *,
    product: Product,
    supplier: Supplier,
    ordered_quantity: int,
    unit_cost: Optional[Decimal] = None,
    expected_delivery_date: Optional[date] = None,
    notes: str = "",
    created_by=None,
    is_demo: bool = False,
) -> PurchaseOrder:
    """Create a DRAFT purchase order. Never auto-approves or auto-orders."""
    if ordered_quantity < 1:
        raise ProcurementWorkflowError("Ordered quantity must be at least 1.")

    cost = unit_cost if unit_cost is not None else product.unit_price
    if cost < Decimal("0.00"):
        raise ProcurementWorkflowError("Unit cost cannot be negative.")

    if expected_delivery_date is None:
        lead_days = (
            product.supplier_lead_time_days
            if supplier.id == product.supplier_id
            else supplier.average_delivery_time
        )
        expected_delivery_date = timezone.localdate() + timedelta(days=lead_days)

    return PurchaseOrder.objects.create(
        workspace=product.workspace,
        po_number=generate_po_number(),
        supplier=supplier,
        product=product,
        ordered_quantity=ordered_quantity,
        unit_cost=cost,
        total_cost=Decimal(ordered_quantity) * cost,
        status=PurchaseOrder.STATUS_DRAFT,
        expected_delivery_date=expected_delivery_date,
        notes=notes,
        created_by=created_by,
        is_demo=is_demo,
    )


@transaction.atomic
def approve_purchase_order(po: PurchaseOrder, user) -> PurchaseOrder:
    """Approve a DRAFT or PENDING_APPROVAL purchase order and add to in_transit_stock."""
    po = PurchaseOrder.objects.select_for_update().select_related("product").get(pk=po.pk)
    if po.status not in (PurchaseOrder.STATUS_DRAFT, PurchaseOrder.STATUS_PENDING_APPROVAL):
        raise ProcurementWorkflowError(f"Cannot approve purchase order in '{po.status}' status.")

    po.status = PurchaseOrder.STATUS_APPROVED
    po.approved_by = user
    po.approved_at = timezone.now()
    po.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])

    product = Product.objects.select_for_update().get(pk=po.product_id)
    product.in_transit_stock += po.ordered_quantity
    product.save(update_fields=["in_transit_stock", "updated_at"])

    try:
        from alerts.models import Alert
        from alerts.services import create_alert_with_dedupe

        create_alert_with_dedupe(
            workspace=po.workspace,
            title=f"PO Approved: {po.po_number} ({product.sku})",
            alert_type=Alert.TYPE_APPROVAL_REQUIRED,
            severity=Alert.SEVERITY_LOW,
            dedupe_key=f"po_approved:{po.id}",
            description=f"Approved {po.ordered_quantity} units from {po.supplier.name}.",
            recommended_action="Track dispatch and create shipment record.",
            product=product,
            supplier=po.supplier,
        )
    except Exception:
        pass
    return po


@transaction.atomic
def mark_po_sent(po: PurchaseOrder) -> PurchaseOrder:
    """Mark an approved PO as sent to the supplier."""
    po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if po.status != PurchaseOrder.STATUS_APPROVED:
        raise ProcurementWorkflowError("Only approved purchase orders can be marked as sent.")
    po.status = PurchaseOrder.STATUS_SENT
    po.save(update_fields=["status", "updated_at"])
    return po


@transaction.atomic
def cancel_purchase_order(po: PurchaseOrder, user=None) -> PurchaseOrder:
    """Cancel an unreceived purchase order and release any in-transit quantity."""
    po = PurchaseOrder.objects.select_for_update().select_related("product").get(pk=po.pk)
    if po.status in (PurchaseOrder.STATUS_RECEIVED, PurchaseOrder.STATUS_CANCELLED):
        raise ProcurementWorkflowError(f"Cannot cancel purchase order in '{po.status}' status.")

    outstanding = po.outstanding_quantity
    if po.status in (
        PurchaseOrder.STATUS_APPROVED,
        PurchaseOrder.STATUS_SENT,
        PurchaseOrder.STATUS_PARTIALLY_RECEIVED,
    ):
        product = Product.objects.select_for_update().get(pk=po.product_id)
        product.in_transit_stock = max(0, product.in_transit_stock - outstanding)
        product.save(update_fields=["in_transit_stock", "updated_at"])

    po.status = PurchaseOrder.STATUS_CANCELLED
    po.save(update_fields=["status", "updated_at"])
    return po


@transaction.atomic
def record_goods_receipt(
    *,
    po: PurchaseOrder,
    quantity_received: int,
    receipt_reference: str,
    received_date: Optional[date] = None,
    rejected_quantity: int = 0,
    notes: str = "",
    user=None,
) -> GoodsReceipt:
    """
    Transactionally process a partial or full goods receipt:
    - Prevents duplicate receipt_reference processing.
    - Prevents receiving more than the outstanding quantity.
    - Updates Product physical & in-transit stock.
    - Logs InventoryMovement, InventoryActivity, and SupplierDeliveryRecord.
    """
    receipt_reference = (receipt_reference or "").strip().upper()
    if not receipt_reference:
        raise ProcurementWorkflowError("Receipt reference is required.")
    if GoodsReceipt.objects.filter(receipt_reference=receipt_reference).exists():
        raise ProcurementWorkflowError(
            f"Duplicate receipt reference '{receipt_reference}' already processed."
        )
    if quantity_received < 1:
        raise ProcurementWorkflowError("Received quantity must be at least 1.")

    po = PurchaseOrder.objects.select_for_update().select_related("product", "supplier").get(pk=po.pk)
    allowed_statuses = (
        PurchaseOrder.STATUS_APPROVED,
        PurchaseOrder.STATUS_SENT,
        PurchaseOrder.STATUS_PARTIALLY_RECEIVED,
    )
    if po.status not in allowed_statuses:
        raise ProcurementWorkflowError(
            f"Cannot receive goods for purchase order in '{po.status}' status."
        )
    if quantity_received > po.outstanding_quantity:
        raise ProcurementWorkflowError(
            f"Cannot receive {quantity_received} units; only {po.outstanding_quantity} unit(s) outstanding."
        )

    rec_date = received_date or timezone.localdate()
    receipt = GoodsReceipt.objects.create(
        purchase_order=po,
        receipt_reference=receipt_reference,
        quantity_received=quantity_received,
        rejected_quantity=max(0, rejected_quantity),
        received_date=rec_date,
        notes=notes,
        received_by=user,
    )

    product = Product.objects.select_for_update().get(pk=po.product_id)
    product.current_stock += quantity_received
    product.in_transit_stock = max(0, product.in_transit_stock - quantity_received)
    product.save(update_fields=["current_stock", "in_transit_stock", "updated_at"])

    po.received_quantity += quantity_received
    po.actual_delivery_date = rec_date
    if po.received_quantity >= po.ordered_quantity:
        po.status = PurchaseOrder.STATUS_RECEIVED
    else:
        po.status = PurchaseOrder.STATUS_PARTIALLY_RECEIVED
    po.save(update_fields=["received_quantity", "actual_delivery_date", "status", "updated_at"])

    InventoryMovement.objects.create(
        product=product,
        movement_type=InventoryMovement.TYPE_RECEIVED,
        quantity=quantity_received,
        physical_stock_after=product.current_stock,
        reference=f"{po.po_number} / {receipt_reference}",
        reason=notes or f"Goods received from {po.supplier.name}.",
        performed_by=user,
    )
    InventoryActivity.objects.create(
        product=product,
        action=InventoryActivity.ACTION_STOCK_ADJUSTED,
        quantity_delta=quantity_received,
        stock_after=product.current_stock,
        notes=f"PO receipt {receipt_reference} ({po.po_number}).",
        performed_by=user,
    )

    promised = po.expected_delivery_date or rec_date
    if po.received_quantity < po.ordered_quantity:
        del_status = SupplierDeliveryRecord.STATUS_PARTIAL
    elif rec_date > promised:
        del_status = SupplierDeliveryRecord.STATUS_LATE
    elif rejected_quantity > 0:
        del_status = SupplierDeliveryRecord.STATUS_REJECTED
    else:
        del_status = SupplierDeliveryRecord.STATUS_ON_TIME

    SupplierDeliveryRecord.objects.create(
        supplier=po.supplier,
        purchase_order_ref=po.po_number,
        product_sku=product.sku,
        product_name=product.name,
        ordered_quantity=po.ordered_quantity,
        received_quantity=po.received_quantity,
        rejected_quantity=max(0, rejected_quantity),
        promised_delivery_date=promised,
        actual_delivery_date=rec_date,
        delivery_status=del_status,
        notes=f"Receipt {receipt_reference}",
    )
    return receipt


def build_replenishment_plan(workspace=None) -> List[InventoryOptimizationResult]:
    """Evaluate all products and return those needing replenishment sorted by urgency."""
    qs = Product.objects.select_related("supplier").all()
    if workspace is not None:
        qs = qs.filter(workspace=workspace)
    products = list(qs)
    results = [calculate_inventory_optimization(p) for p in products]
    results.sort(
        key=lambda r: (
            0 if r.needs_replenishment else 1,
            r.days_of_inventory_remaining if r.days_of_inventory_remaining is not None else 99999.0,
        )
    )
    return results
