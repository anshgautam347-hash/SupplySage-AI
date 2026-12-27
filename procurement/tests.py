from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from inventory.models import InventoryMovement, Product
from inventory.optimization import calculate_inventory_optimization
from suppliers.models import Supplier, SupplierDeliveryRecord

from .models import PurchaseOrder
from .services import (
    ProcurementWorkflowError,
    approve_purchase_order,
    cancel_purchase_order,
    create_purchase_order,
    rank_suppliers_for_product,
    record_goods_receipt,
)


class ProcurementWorkflowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="mgr", password="StrongPassword!123")
        self.supplier_a = Supplier.objects.create(
            name="Primary Vendor", contact_person="A", email="a@example.com",
            phone="1", location="Chicago", average_delivery_time=7, reliability_score=Decimal("92.00"),
        )
        self.supplier_b = Supplier.objects.create(
            name="Alt Vendor", contact_person="B", email="b@example.com",
            phone="2", location="Dallas", average_delivery_time=5, reliability_score=Decimal("88.00"),
        )
        self.product = Product.objects.create(
            name="Precision Sensor", sku="PROC-01", category="Electronics",
            current_stock=20, reorder_level=30, unit_price=Decimal("40.00"),
            average_daily_demand=Decimal("6.00"), supplier=self.supplier_a, supplier_lead_time_days=7,
        )

    def test_optimization_calculates_rop_safety_stock_and_eoq(self):
        opt = calculate_inventory_optimization(self.product)
        self.assertGreater(opt.dynamic_reorder_point, 0)
        self.assertGreater(opt.safety_stock, 0)
        self.assertIsNotNone(opt.eoq)
        self.assertTrue(opt.needs_replenishment)
        self.assertGreater(opt.recommended_order_quantity, 0)

    def test_supplier_ranking_distinguishes_measured_vs_configured(self):
        today = timezone.localdate()
        SupplierDeliveryRecord.objects.create(
            supplier=self.supplier_b, product_sku="PROC-01",
            ordered_quantity=100, received_quantity=100,
            promised_delivery_date=today - timedelta(days=2),
            actual_delivery_date=today - timedelta(days=2),
            delivery_status=SupplierDeliveryRecord.STATUS_ON_TIME,
        )
        ranked = rank_suppliers_for_product(self.product)
        by_name = {o.supplier.name: o for o in ranked}
        self.assertEqual(by_name["Alt Vendor"].data_source, "measured_history")
        self.assertEqual(by_name["Primary Vendor"].data_source, "configured_supplier_info")

    def test_full_po_partial_receipt_and_duplicate_prevention(self):
        po = create_purchase_order(
            product=self.product, supplier=self.supplier_a, ordered_quantity=100, created_by=self.user
        )
        self.assertEqual(po.status, PurchaseOrder.STATUS_DRAFT)

        # Cannot receive a DRAFT PO
        with self.assertRaises(ProcurementWorkflowError):
            record_goods_receipt(po=po, quantity_received=50, receipt_reference="GRN-BAD", user=self.user)

        po = approve_purchase_order(po, self.user)
        self.product.refresh_from_db()
        self.assertEqual(self.product.in_transit_stock, 100)

        # First partial receipt: 60 units
        record_goods_receipt(po=po, quantity_received=60, receipt_reference="GRN-001", user=self.user)
        po.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.STATUS_PARTIALLY_RECEIVED)
        self.assertEqual(po.outstanding_quantity, 40)
        self.assertEqual(self.product.current_stock, 80)
        self.assertEqual(self.product.in_transit_stock, 40)

        # Duplicate receipt reference blocked
        with self.assertRaises(ProcurementWorkflowError):
            record_goods_receipt(po=po, quantity_received=10, receipt_reference="GRN-001", user=self.user)

        # Over-receipt blocked
        with self.assertRaises(ProcurementWorkflowError):
            record_goods_receipt(po=po, quantity_received=50, receipt_reference="GRN-OVER", user=self.user)

        # Remaining 40 units
        record_goods_receipt(po=po, quantity_received=40, receipt_reference="GRN-002", user=self.user)
        po.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.STATUS_RECEIVED)
        self.assertEqual(self.product.current_stock, 120)
        self.assertEqual(self.product.in_transit_stock, 0)
        self.assertEqual(InventoryMovement.objects.filter(product=self.product).count(), 2)
        self.assertEqual(SupplierDeliveryRecord.objects.filter(supplier=self.supplier_a).count(), 2)

    def test_cancel_releases_in_transit_stock(self):
        po = create_purchase_order(product=self.product, supplier=self.supplier_a, ordered_quantity=50)
        approve_purchase_order(po, self.user)
        cancel_purchase_order(po, self.user)
        self.product.refresh_from_db()
        self.assertEqual(self.product.in_transit_stock, 0)

    def test_procurement_views_render(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("procurement:list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("procurement:planner")).status_code, 200)
