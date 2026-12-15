from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier

from .models import DemandRecord
from .services import generate_demand_forecast


class ForecastingServiceTests(TestCase):
    def setUp(self):
        self.supplier = Supplier.objects.create(
            name="Forecast Supplier",
            contact_person="Sam Lee",
            email="sam@example.com",
            phone="+1-555-0303",
            location="Denver, USA",
            average_delivery_time=7,
            reliability_score=Decimal("90.00"),
        )
        self.product = Product.objects.create(
            name="Sensor Module",
            sku="SENS-10",
            category="Electronics",
            current_stock=100,
            reorder_level=30,
            unit_price=Decimal("25.00"),
            average_daily_demand=Decimal("10.00"),
            supplier=self.supplier,
            supplier_lead_time_days=7,
        )

    def test_insufficient_data_handled_gracefully(self):
        result = generate_demand_forecast(self.product)
        self.assertFalse(result.has_sufficient_data)
        self.assertEqual(result.model_used, "insufficient_data")
        self.assertEqual(result.forecast_values, [])

    def test_moving_average_baseline_with_short_history(self):
        start = date(2026, 11, 1)
        for idx, units in enumerate([10, 12, 14, 10, 14]):
            DemandRecord.objects.create(
                product=self.product,
                date=start + timedelta(days=idx),
                units_demanded=units,
            )
        result = generate_demand_forecast(self.product, horizon_days=7, prefer_ml=True)
        self.assertTrue(result.has_sufficient_data)
        self.assertEqual(result.model_used, "moving_average")
        self.assertEqual(len(result.forecast_values), 7)
        self.assertEqual(result.moving_average_7d, 12.0)

    def test_sklearn_ridge_used_with_sufficient_history(self):
        start = date(2026, 10, 1)
        for idx in range(21):
            DemandRecord.objects.create(
                product=self.product,
                date=start + timedelta(days=idx),
                units_demanded=10 + idx // 3,
            )
        result = generate_demand_forecast(self.product, horizon_days=7, prefer_ml=True)
        self.assertTrue(result.has_sufficient_data)
        self.assertEqual(result.model_used, "linear_regression_ml")
        self.assertEqual(len(result.forecast_values), 7)
        self.assertTrue(all(val >= 0 for val in result.forecast_values))

    def test_forecast_view_renders(self):
        resp = self.client.get(reverse("forecasting:overview"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Sensor Module")
