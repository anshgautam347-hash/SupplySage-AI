from datetime import date, timedelta
from decimal import Decimal

import numpy as np
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .evaluation import evaluate_product_forecasts
from .models import DemandRecord
from .services import generate_demand_forecast


class ForecastingServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="fc_user", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Forecast Supplier",
            contact_person="Sam Lee",
            email="sam@example.com",
            phone="+1-555-0303",
            location="Denver, USA",
            average_delivery_time=7,
            reliability_score=Decimal("90.00"),
        )
        self.product = Product.objects.create(
            workspace=self.workspace,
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
        self.client.force_login(self.user)
        resp = self.client.get(reverse("forecasting:overview"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Sensor Module")


class ForecastEvaluationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="eval_user", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Eval Supplier",
            contact_person="Dana White",
            email="dana@example.com",
            phone="+1-555-0311",
            location="Denver, USA",
            average_delivery_time=6,
            reliability_score=Decimal("93.00"),
        )
        self.product = Product.objects.create(
            workspace=self.workspace,
            name="Precision Actuator",
            sku="EVAL-10",
            category="Mechanical",
            current_stock=120,
            reorder_level=30,
            unit_price=Decimal("30.00"),
            average_daily_demand=Decimal("10.00"),
            supplier=self.supplier,
            supplier_lead_time_days=6,
        )

    def test_insufficient_data_handled_gracefully(self):
        start = date(2026, 11, 1)
        for idx in range(4):
            DemandRecord.objects.create(
                product=self.product,
                date=start + timedelta(days=idx),
                units_demanded=10 + idx,
            )
        eval_res = evaluate_product_forecasts(self.product)
        self.assertFalse(eval_res.has_sufficient_data)
        self.assertEqual(eval_res.total_records, 4)

    def test_chronological_split_and_mae_rmse_calculations(self):
        start = date(2026, 10, 1)
        # Clear upward linear trend so Ridge outperforms static Moving Average on holdout
        for idx in range(24):
            DemandRecord.objects.create(
                product=self.product,
                date=start + timedelta(days=idx),
                units_demanded=10 + idx * 2,
            )

        eval_res = evaluate_product_forecasts(self.product, test_days=6)
        self.assertTrue(eval_res.has_sufficient_data)
        self.assertEqual(eval_res.train_size, 18)
        self.assertEqual(eval_res.test_size, 6)

        # Verify strict chronological separation (train end < test start)
        self.assertLess(eval_res.train_date_range["end"], eval_res.test_date_range["start"])

        actual = np.array(eval_res.actual_values, dtype=float)
        ma_pred = np.array(eval_res.moving_average.predictions, dtype=float)
        expected_ma_mae = round(float(np.mean(np.abs(actual - ma_pred))), 4)
        expected_ma_rmse = round(float(np.sqrt(np.mean((actual - ma_pred) ** 2))), 4)

        self.assertEqual(eval_res.moving_average.mae, expected_ma_mae)
        self.assertEqual(eval_res.moving_average.rmse, expected_ma_rmse)
        self.assertTrue(eval_res.ridge_regression.evaluated)
        self.assertEqual(eval_res.better_model, "linear_regression_ml")
        self.assertLess(eval_res.ridge_regression.rmse, eval_res.moving_average.rmse)

    def test_evaluation_api_endpoint(self):
        start = date(2026, 10, 1)
        for idx in range(20):
            DemandRecord.objects.create(
                product=self.product,
                date=start + timedelta(days=idx),
                units_demanded=12 + (idx % 3),
            )

        self.client.force_login(self.user)
        url = reverse("api-forecast-evaluate", args=[self.product.pk])
        resp = self.client.get(url, {"test_days": 5})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["has_sufficient_data"])
        self.assertEqual(len(data["actual_values"]), 5)
        self.assertIn("moving_average", data)
        self.assertIn("ridge_regression", data)
        self.assertIn("better_model", data)

        # Invalid query parameter -> 400
        bad_resp = self.client.get(url, {"test_days": 1})
        self.assertEqual(bad_resp.status_code, 400)

        # Missing product -> 404
        missing_resp = self.client.get(reverse("api-forecast-evaluate", args=[999999]))
        self.assertEqual(missing_resp.status_code, 404)
