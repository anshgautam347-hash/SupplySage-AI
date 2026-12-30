from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from ai_copilot.intent import validate_intent
from ai_copilot.rescue_plan import build_rescue_plan
from ai_copilot.resolver import AmbiguousProductError, ProductNotFoundError
from inventory.models import Product
from suppliers.models import Supplier
from workspaces.services import get_user_workspace


class IntentTests(TestCase):
    def test_valid_simulation_passes(self):
        result = validate_intent({
            "intent": "simulate", "product": "TST-001",
            "demand_increase_pct": 25, "supplier_delay_days": 5, "duration_days": 30,
        })
        self.assertEqual(result["supplier_delay_days"], 5.0)

    def test_valid_new_intents_pass(self):
        self.assertEqual(
            validate_intent({"intent": "high_risk_summary"})["intent"],
            "high_risk_summary",
        )
        self.assertEqual(
            validate_intent({"intent": "financial_exposure"})["intent"],
            "financial_exposure",
        )
        self.assertEqual(
            validate_intent({"intent": "compare_strategies", "product": "TST-001"})["product"],
            "TST-001",
        )

    def test_demand_out_of_range_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_intent({
                "intent": "simulate", "product": "TST-001",
                "demand_increase_pct": 900, "supplier_delay_days": 5, "duration_days": 30,
            })

    def test_unknown_intent_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_intent({"intent": "place_order", "product": "TST-001"})

    def test_missing_product_rejected_for_product_intent(self):
        with self.assertRaises(ValueError):
            validate_intent({"intent": "compare_strategies"})


class OrchestratorTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="copilot_user", password="StrongPassword!123")
        supplier = Supplier.objects.create(
            name="Test Supplier", contact_person="A", email="a@example.com",
            phone="1", location="X", average_delivery_time=7,
            reliability_score=Decimal("82"),
        )
        Product.objects.create(
            name="Test Belt", sku="TST-001", category="Parts", current_stock=20,
            reorder_level=30, unit_price=Decimal("15"), average_daily_demand=Decimal("6"),
            supplier=supplier, supplier_lead_time_days=7,
        )

    @patch("ai_copilot.orchestrator.ask_gemini",
           return_value='{"intent": "explain_risk", "product": "TST-001"}')
    def test_risk_question_returns_risk(self, _mock):
        from ai_copilot.orchestrator import answer
        result = answer("Is Test Belt at risk?")
        self.assertEqual(result["type"], "risk")
        self.assertEqual(result["product"], "TST-001")
        self.assertIn("contributing_factors", result)

    @patch("ai_copilot.orchestrator.ask_gemini",
           return_value='{"intent": "high_risk_summary"}')
    def test_high_risk_summary_intent(self, _mock):
        from ai_copilot.orchestrator import answer
        result = answer("Which products have the highest stockout risk?")
        self.assertEqual(result["type"], "high_risk_summary")
        self.assertEqual(result["high_risk_count"], 1)
        self.assertEqual(len(result["products"]), 1)

    @patch("ai_copilot.orchestrator.ask_gemini",
           return_value='{"intent": "compare_strategies", "product": "TST-001", "demand_increase_pct": 20, "supplier_delay_days": 5, "duration_days": 30}')
    def test_compare_strategies_intent(self, _mock):
        from ai_copilot.orchestrator import answer
        result = answer("Compare strategies for TST-001")
        self.assertEqual(result["type"], "strategy_comparison")
        self.assertIn("traditional", result)
        self.assertIn("supplysage", result)
        self.assertIn("trade_offs", result)

    @patch("ai_copilot.orchestrator.ask_gemini",
           return_value='{"intent": "financial_exposure"}')
    def test_financial_exposure_intent(self, _mock):
        from ai_copilot.orchestrator import answer
        result = answer("Explain the financial exposure")
        self.assertEqual(result["type"], "financial_exposure")
        self.assertEqual(result["total_inventory_value"], 300.0)

    @patch("ai_copilot.orchestrator.ask_gemini", return_value="not valid json {{{")
    def test_malformed_json_raises_value_error(self, _mock):
        from ai_copilot.orchestrator import answer
        with self.assertRaises(ValueError):
            answer("Broken reply")

    @patch("ai_copilot.orchestrator.ask_gemini",
           return_value='{"intent": "explain_risk", "product": "MISSING-999"}')
    def test_missing_product_raises_not_found(self, _mock):
        from ai_copilot.orchestrator import answer
        with self.assertRaises(ProductNotFoundError):
            answer("Risk for MISSING-999")

    @patch("ai_copilot.orchestrator.ask_gemini", side_effect=RuntimeError("API timeout"))
    def test_api_failure_returns_503(self, _mock):
        self.client.force_login(self.user)
        resp = self.client.post(
            reverse("ai_copilot:ask"),
            data='{"question": "Explain risk for TST-001"}',
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 503)
        self.assertIn("error", resp.json())

    @patch("ai_copilot.orchestrator.ask_gemini", return_value='{"intent": "unsupported"}')
    def test_unrelated_question_is_rejected(self, _mock):
        from ai_copilot.orchestrator import answer
        with self.assertRaises(ValueError):
            answer("What is the weather in Tokyo?")

    def test_ambiguous_product_name_raises_error(self):
        ws = get_user_workspace(self.user)
        sup = Supplier.objects.create(
            workspace=ws, name="Amb Sup", contact_person="A", email="a@a.com",
            phone="1", location="NY", average_delivery_time=5, reliability_score=Decimal("90"),
        )
        Product.objects.create(
            workspace=ws, name="Alpha Valve", sku="AMB-1", category="Parts", current_stock=10,
            reorder_level=5, unit_price=Decimal("5"), average_daily_demand=Decimal("1"),
            supplier=sup, supplier_lead_time_days=5,
        )
        Product.objects.create(
            workspace=ws, name="Beta Valve", sku="AMB-2", category="Parts", current_stock=10,
            reorder_level=5, unit_price=Decimal("5"), average_daily_demand=Decimal("1"),
            supplier=sup, supplier_lead_time_days=5,
        )
        from ai_copilot.resolver import resolve_product
        with self.assertRaises(AmbiguousProductError):
            resolve_product("Valve", workspace=ws)


class RescuePlanTests(TestCase):
    def setUp(self):
        user = User.objects.create_user(username="rescue_user", password="StrongPassword!123")
        self.workspace = get_user_workspace(user)
        self.slow = self._supplier("Slow Parts", 18)
        self.fast = self._supplier("Fast Parts", 5)
        self.product = self._product("Sensor", "S-1", self.slow, 18, stock=20)

    def _supplier(self, name, days):
        return Supplier.objects.create(
            workspace=self.workspace, name=name, contact_person="A", email="a@example.com",
            phone="1", location="X", average_delivery_time=days, reliability_score=Decimal("90"),
        )

    def _product(self, name, sku, supplier, lead, stock, category="Electronics"):
        return Product.objects.create(
            workspace=self.workspace, name=name, sku=sku, category=category, current_stock=stock,
            reorder_level=5, unit_price=Decimal("10"), average_daily_demand=Decimal("10"),
            supplier=supplier, supplier_lead_time_days=lead,
        )

    def test_gap_and_bridge_numbers(self):
        self._product("Fan", "F-1", self.fast, 5, stock=9999)
        plan = build_rescue_plan(self.product)
        # 10 a day for 18 days = 180 needed, 20 in stock, so 160 short over 16 days.
        self.assertEqual((plan["units_short"], plan["days_short"]), (160, 16))
        best = plan["options"][1]
        # Arrives day 5: days 2-4 are lost (30), the other 130 are bridged.
        self.assertEqual((best["quantity"], best["units_short"]), (130, 30))
        self.assertTrue(best["recommended"])

    def test_supplier_of_other_category_is_not_suggested(self):
        self._product("Tape", "T-1", self.fast, 5, stock=9999, category="Packaging")
        self.assertEqual(len(build_rescue_plan(self.product)["options"]), 1)

    def test_live_changes_and_healthy_stock(self):
        self.product.current_stock = 500
        self.product.save()
        self.assertEqual(build_rescue_plan(workspace=self.workspace)["options"], [])
        self.product.delete()
        self.assertEqual(build_rescue_plan(workspace=self.workspace)["steps"], [])

    def test_out_of_stock_product(self):
        self.product.current_stock = 0
        self.product.save()
        plan = build_rescue_plan(self.product)
        self.assertIn("is out of stock", plan["explanation"])
        self.assertEqual(plan["units_short"], 180)

    @patch("ai_copilot.orchestrator.ask_gemini", return_value='{"intent": "rescue_plan", "product": "Sensor"}')
    def test_chat_question_returns_plan(self, _gemini):
        from ai_copilot.orchestrator import answer
        self.assertEqual(answer("What should I do about Sensor?", self.workspace)["type"], "rescue_plan")
