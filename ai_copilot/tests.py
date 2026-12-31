import json
import re
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from google.genai.errors import APIError

from ai_copilot import gemini_client
from ai_copilot.intent import validate_intent
from ai_copilot.rescue_plan import build_rescue_plan
from ai_copilot.resolver import AmbiguousProductError, ProductNotFoundError, resolve_product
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

    def test_every_answer_is_clean_for_people(self):
        """No Python objects or technical wording may reach the chat screen."""
        from ai_copilot.orchestrator import answer
        self._product("Fan", "F-1", self.fast, 5, stock=9999)
        scenario = {"demand_increase_pct": 30, "supplier_delay_days": 7, "duration_days": 30}
        for intent in (
            {"intent": "simulate", "product": "Sensor", **scenario},
            {"intent": "compare_strategies", "product": "Sensor"},
            {"intent": "financial_exposure"},
            {"intent": "financial_exposure", "product": "Sensor", **scenario},
            {"intent": "explain_risk", "product": "Sensor"},
            {"intent": "explain_risk", "product": "Fan"},
            {"intent": "high_risk_summary"}, {"intent": "stock_status"},
            {"intent": "stock_status", "product": "Sensor"}, {"intent": "rescue_plan"},
            {"intent": "replenishment_recommendations"}, {"intent": "supplier_performance"},
            {"intent": "delayed_shipments"}, {"intent": "excess_inventory"},
        ):
            with self.subTest(intent=intent), patch(
                "ai_copilot.orchestrator.ask_gemini", return_value=json.dumps(intent)
            ):
                result = answer("question", self.workspace)
                json.dumps(result)  # fails if a Python object is left inside
                for word in ("(s)", "SKU", "heuristic", "stochastic", "acquisition"):
                    self.assertNotIn(word, result["explanation"])

    def test_product_is_understood_when_spoken_or_misspelled(self):
        fan = self._product("Cooling Fan", "ELEC-103", self.fast, 5, stock=50)
        wrap = self._product("Pallet Wrap", "PKG-401", self.fast, 5, stock=50)
        for said in ("elec 103", "ELEC103", "Elec one zero three", "alec 103", "103", "cooling fans",
                     "coolin fan", "Cooling Fan (ELEC-103)", "cooling"):
            self.assertEqual(resolve_product(said, self.workspace), fan, said)
        for said in ("palette wrap", "pkg 401", "palet rap"):
            self.assertEqual(resolve_product(said, self.workspace), wrap, said)
        self.assertEqual(resolve_product("censor", self.workspace), self.product)
        for said in ("laptop", "PKG 103", "999"):
            with self.assertRaises(ProductNotFoundError, msg=said):
                resolve_product(said, self.workspace)
        self._product("Cooling Pad", "ELEC-900", self.fast, 5, stock=50)
        with self.assertRaises(AmbiguousProductError):
            resolve_product("cooling", self.workspace)

    def test_unknown_product_gets_a_helpful_reply(self):
        self.client.force_login(User.objects.get(username="rescue_user"))
        with patch("ai_copilot.orchestrator.ask_gemini",
                   return_value='{"intent": "explain_risk", "product": "Laptop"}') as gemini:
            response = self.client.post(reverse("ai_copilot:ask"), '{"question": "Risk of laptop?"}',
                                        content_type="application/json")
        self.assertIn("Sensor | S-1", gemini.call_args.args[0])
        self.assertIn("Did you mean", response.json()["error"])
        self.assertEqual(response.json()["suggestions"], ["Risk of Sensor?"])
        with patch("ai_copilot.orchestrator.ask_gemini") as gemini:
            response = self.client.post(reverse("ai_copilot:ask"), '{"question": "Hi!"}', content_type="application/json")
        self.assertEqual(response.json()["type"], "chat")
        gemini.assert_not_called()

    def test_marathi_answers_match_english_numbers(self):
        """Every answer exists in Marathi, with exactly the same figures as in English."""
        from ai_copilot import language
        from ai_copilot.orchestrator import answer
        self._product("Fan", "F-1", self.fast, 5, stock=9999)
        change = {"demand_increase_pct": 30, "supplier_delay_days": 7, "duration_days": 30}
        language.missing.clear()
        for intent in (
            {"intent": "simulate", "product": "Sensor", **change}, {"intent": "simulate", "product": "Fan"},
            {"intent": "compare_strategies", "product": "Sensor"}, {"intent": "compare_strategies", "product": "Fan"},
            {"intent": "financial_exposure"}, {"intent": "financial_exposure", "product": "Fan"},
            {"intent": "explain_risk", "product": "Sensor"}, {"intent": "explain_risk", "product": "Fan"},
            {"intent": "high_risk_summary"}, {"intent": "stock_status"}, {"intent": "stock_status", "product": "Fan"},
            {"intent": "rescue_plan"}, {"intent": "rescue_plan", "product": "Fan"},
            {"intent": "replenishment_recommendations"}, {"intent": "supplier_performance"},
            {"intent": "delayed_shipments"}, {"intent": "excess_inventory"},
        ):
            with self.subTest(intent=intent), patch(
                "ai_copilot.orchestrator.ask_gemini", return_value=json.dumps(intent)
            ):
                english = answer("question", self.workspace)
                with language.use("mr"):
                    marathi = answer("question", self.workspace)
                self.assertRegex(marathi["explanation"], "[\u0900-\u097F]")
                words = ("explanation", "steps", "reasons", "advice", "assumptions")
                for key in english:
                    if key in words:
                        figures = [sorted(re.findall(r"\d[\d,.]*\d|\d", str(side[key]))) for side in (english, marathi)]
                        self.assertEqual(*figures, key)
                    elif key not in ("options", "shipments"):
                        self.assertEqual(english[key], marathi[key], key)
        self.assertEqual(language.missing, set())

    def test_language_follows_each_message(self):
        self.client.force_login(User.objects.get(username="rescue_user"))
        reply = '{"intent": "stock_status", "product": "सेन्सर"}'
        for question, last, expected in (
            ("सेन्सर कधी संपेल?", "en", "mr"), ("Sensor kadhi sampel?", "en", "mr"),
            ("When will Sensor run out?", "mr", "en"), ("Sensor", "mr", "mr"), ("Sensor", "en", "en"),
        ):
            with patch("ai_copilot.orchestrator.ask_gemini", return_value=reply):
                data = self.client.post(reverse("ai_copilot:ask"), json.dumps({"question": question, "lang": last}),
                                        content_type="application/json").json()
            self.assertEqual((data["lang"], data["product_name"]), (expected, "Sensor"), question)


class OneSensorCase(TestCase):
    def setUp(self):
        user = User.objects.create_user("voice_user", password="pass12345")
        self.workspace = get_user_workspace(user)
        self.client.force_login(user)
        supplier = Supplier.objects.create(
            workspace=self.workspace, name="Fast Parts", contact_person="A", email="f@example.com", phone="1",
            location="X", average_delivery_time=5, reliability_score=Decimal("90"),
        )
        Product.objects.create(
            workspace=self.workspace, name="Sensor", sku="S-1", category="Parts", supplier=supplier, current_stock=1,
            reorder_level=5, unit_price=Decimal("2"), average_daily_demand=Decimal("1"), supplier_lead_time_days=5,
        )


class VoiceTests(OneSensorCase):
    WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "

    def _speak(self, audio=None, lang="en"):
        return self.client.post(reverse("ai_copilot:voice") + f"?lang={lang}", audio or self.WAV, content_type="audio/wav")

    def test_one_call_hears_and_answers_in_the_spoken_language(self):
        for said, lang, last in (("सेन्सर कधी संपेल?", "mr", "en"), ("When will Sensor run out?", "en", "mr"), ("Sensor", "mr", "mr")):
            reply = json.dumps({"text": f" {said} ", "intent": "stock_status", "product": "S-1"})
            with patch("ai_copilot.orchestrator.ask_gemini", return_value=reply) as gemini:
                data = self._speak(lang=last).json()
            gemini.assert_called_once()
            self.assertIn("Sensor | S-1", gemini.call_args.args[0])
            self.assertEqual(gemini.call_args.args[1], self.WAV)
            self.assertEqual((data["heard"], data["lang"], data["product_name"]), (said, lang, "Sensor"))

    def test_friendly_replies_keep_the_words(self):
        for reply in ({"text": "Laptop?", "intent": "stock_status", "product": "Laptop"}, {"text": "Sing", "intent": "unsupported"}):
            with patch("ai_copilot.orchestrator.ask_gemini", return_value=json.dumps(reply)):
                response = self._speak()
            self.assertEqual((response.status_code, response.json()["heard"]), (400, reply["text"]))

    def test_silence_and_failures(self):
        with patch("ai_copilot.orchestrator.ask_gemini", return_value='{"text": ""}'):
            self.assertEqual(self._speak().json(), {"heard": ""})
        for broken in ({"return_value": "[]"}, {"return_value": "oops"}, {"side_effect": RuntimeError("busy")}):
            with patch("ai_copilot.orchestrator.ask_gemini", **broken):
                self.assertEqual(self._speak().status_code, 503)

    def test_only_short_wav_recordings_from_signed_in_people(self):
        with patch("ai_copilot.orchestrator.ask_gemini") as gemini:
            self.assertEqual(self._speak(b"not audio").status_code, 400)
            self.assertEqual(self._speak(self.WAV + b"0" * 1_000_000).status_code, 413)
            self.client.logout()
            self.assertEqual(self._speak().status_code, 302)
        gemini.assert_not_called()


@override_settings(GEMINI_API_KEY="test-key", GEMINI_MODEL="model-a")
class GeminiSpeedTests(TestCase):
    def setUp(self):
        gemini_client._resting.clear()
        gemini_client._no_minimal.clear()
        self.calls = []

    def _ask(self, problems):
        """problems: model -> (code, message), or a function of the thinking setting."""
        def generate(model, contents, config):
            quick = config.thinking_config is not None
            self.calls.append((model, quick))
            problem = problems.get(model)
            problem = problem(quick) if callable(problem) else problem
            if problem:
                raise APIError(problem[0], {"error": {"message": problem[1]}})
            return SimpleNamespace(text="{}")
        client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
        with patch.object(gemini_client, "_client", return_value=client):
            return gemini_client.ask_gemini("question")

    def test_uses_the_quickest_thinking_setting(self):
        self._ask({})
        self.assertEqual(self.calls, [("model-a", True)])

    def test_model_without_that_setting_is_remembered(self):
        problems = {"model-a": lambda quick: (400, "Request contains an invalid argument.") if quick else None}
        self._ask(problems)
        self._ask(problems)
        self.assertEqual(self.calls, [("model-a", True), ("model-a", False), ("model-a", False)])

    def test_unavailable_model_is_not_tried_first_again(self):
        with self.assertLogs("ai_copilot.gemini_client", "WARNING"):
            self._ask({"model-a": (429, "quota")})
        self._ask({"model-a": (429, "quota")})
        self.assertEqual([m for m, _ in self.calls], ["model-a", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite"])

    def test_wrong_key_is_reported(self):
        with self.assertRaises(RuntimeError):
            self._ask({"model-a": (400, "API key not valid")})
        self.assertEqual(self.calls, [("model-a", True), ("model-a", False)])
        self.assertEqual(gemini_client._no_minimal, set())


class ShortAnswerTests(OneSensorCase):
    """A question about one detail gets that detail, not a report."""

    def _ask(self, question, product="", gemini=None):
        with patch("ai_copilot.orchestrator.ask_gemini", return_value=json.dumps(gemini)) as call:
            data = self.client.post(reverse("ai_copilot:ask"), json.dumps({"question": question, "product": product}),
                                    content_type="application/json").json()
        return data, call.called

    def test_simple_questions_are_exact_and_need_no_ai(self):
        for question, expected in (
            ("Tell me Sensor supplier name", "The supplier for Sensor is Fast Parts."),
            ("who supplies the sensor?", "The supplier for Sensor is Fast Parts."),
            ("What is the price of S-1?", "Sensor costs $2.00 per unit."),
            ("How many sensors do we have?", "You have 1 unit of Sensor."),
            ("How long does Sensor take to arrive?", "Sensor takes 5 days to arrive from Fast Parts."),
            ("Fast Parts phone number", "Call A at Fast Parts on 1."),
            ("What does Fast supply?", "Fast Parts supplies Sensor."),
            ("How many suppliers do we have?", "You have 1 supplier."),
            ("सेन्सरचा पुरवठादार कोण आहे?", "Sensor चा पुरवठादार Fast Parts आहे."),
        ):
            data, used_ai = self._ask(question)
            self.assertEqual((data["type"], data["explanation"], used_ai), ("fact", expected, False), question)
            self.assertFalse(data["how"], question)

    def test_it_means_the_last_product(self):
        for question in ("What is its price?", "price?", "त्याची किंमत किती?"):
            data, used_ai = self._ask(question, product="S-1")
            self.assertEqual((data["facts"], data["sku"], used_ai), (["price"], "S-1", False), question)

    def test_bigger_questions_are_left_to_the_ai(self):
        for question in ("What should I do about Sensor?", "Which products need reorder?", "What is short right now?", "why is sensor low",
                         "Sensor if demand rises 30%", "show stock", "what to order", "Compare Sensor and Fast Parts price", "price?"):
            _, used_ai = self._ask(question, product="" if question == "price?" else "S-1", gemini={"intent": "stock_status"})
            self.assertTrue(used_ai, question)

    def test_calculation_only_when_asked(self):
        self.assertFalse(self._ask("How many Sensor should I order?")[0]["show_how"])
        data, _ = self._ask("How is Sensor order quantity calculated?")
        self.assertTrue(data["show_how"] and data["how"])
        for question in ("How is this calculated?", "हे कसे काढले?"):
            data, used_ai = self._ask(question)
            self.assertEqual((data["type"], used_ai), ("how", False))

    def test_one_product_never_gets_the_whole_reorder_list(self):
        data, _ = self._ask("Sensor needs what now exactly", gemini={"intent": "replenishment_recommendations", "product": "S-1"})
        self.assertEqual((data["type"], data["facts"]), ("fact", ["order_quantity"]))

    def test_every_short_answer_exists_in_marathi(self):
        from ai_copilot import language
        from ai_copilot.facts import FACTS, RANKED_BY, answer_facts, answer_ranking
        language.missing.clear()
        idle = Product.objects.create(
            workspace=self.workspace, name="Idle", sku="I-1", category="Parts", supplier=Supplier.objects.get(name="Fast Parts"),
            current_stock=0, reorder_level=0, unit_price=Decimal("2"), average_daily_demand=Decimal("0"), supplier_lead_time_days=5)
        with language.use("mr"):
            for stock in (0, 3, 9999):
                Product.objects.filter(workspace=self.workspace).update(current_stock=stock)
                for product in Product.objects.filter(workspace=self.workspace):
                    self.assertRegex(answer_facts(sorted(FACTS), product, None, self.workspace)["explanation"], "[\u0900-\u097F]")
            for supplier in Supplier.objects.filter(workspace=self.workspace):
                answer_facts(["phone", "email", "location", "reliability", "delivery_days"], None, supplier, self.workspace)
                answer_facts(["supplier"], None, supplier, self.workspace)
            answer_facts(["all_products", "all_suppliers", "total_value"], workspace=self.workspace)
            for by, order in RANKED_BY:
                answer_ranking(by, order, self.workspace)
        self.assertEqual((language.missing, idle.pk is not None), (set(), True))

    def test_supplier_lists_and_wrong_counts(self):
        for question, expected in (
            ("Supplier che nav bol", "तुमच्याकडे 1 पुरवठादार आहेत."), ("sagle supplier sang", "तुमच्याकडे 1 पुरवठादार आहेत."),
            ("If there are 6 suppliers then why you give 4 products", "You have 1 supplier, not 6."),
            ("Do we have 1 supplier?", "Yes, you have 1 supplier."), ("why only 3 products?", "You have 1 product, not 3."),
        ):
            data, used_ai = self._ask(question)
            self.assertTrue(data["explanation"].startswith(expected), (question, data["explanation"]))
            self.assertEqual((data["lines"], used_ai), (["Sensor"] if "products?" in question else ["Fast Parts"], False))
        for question in ("top 3 suppliers", "should I order 5 products", "sold 5 products"):
            self.assertTrue(self._ask(question, gemini={"intent": "supplier_performance"})[1], question)

    def test_best_supplier_comes_first(self):
        from suppliers.services import get_all_supplier_performance
        for name, score in (("Weak Co", 80), ("Strong Co", 94)):
            Supplier.objects.create(workspace=self.workspace, name=name, contact_person="A", email="a@example.com", phone="1", location="X",
                                    average_delivery_time=5, reliability_score=Decimal(score))
        self.assertEqual([m.supplier.name for m in get_all_supplier_performance(self.workspace)], ["Strong Co", "Fast Parts", "Weak Co"])
