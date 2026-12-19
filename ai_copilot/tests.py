from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from ai_copilot.intent import validate_intent
from inventory.models import Product
from suppliers.models import Supplier


class IntentTests(TestCase):
    def test_valid_simulation_passes(self):
        result = validate_intent({
            "intent": "simulate", "product": "TST-001",
            "demand_increase_pct": 25, "supplier_delay_days": 5, "duration_days": 30,
        })
        self.assertEqual(result["supplier_delay_days"], 5.0)

    def test_demand_out_of_range_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_intent({
                "intent": "simulate", "product": "TST-001",
                "demand_increase_pct": 900, "supplier_delay_days": 5, "duration_days": 30,
            })

    def test_unknown_intent_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_intent({"intent": "place_order", "product": "TST-001"})


class OrchestratorTests(TestCase):
    def setUp(self):
        supplier = Supplier.objects.create(
            name="Test Supplier", contact_person="A", email="a@example.com",
            phone="1", location="X", average_delivery_time=7,
            reliability_score=Decimal("90"),
        )
        Product.objects.create(
            name="Test Belt", sku="TST-001", category="Parts", current_stock=50,
            reorder_level=10, unit_price=Decimal("5"), average_daily_demand=Decimal("4"),
            supplier=supplier, supplier_lead_time_days=7,
        )

    @patch("ai_copilot.orchestrator.ask_gemini",
           return_value='{"intent": "explain_risk", "product": "TST-001"}')
    def test_risk_question_returns_risk(self, _mock):
        from ai_copilot.orchestrator import answer
        result = answer("Is Test Belt at risk?")
        self.assertEqual(result["type"], "risk")
        self.assertEqual(result["product"], "TST-001")
