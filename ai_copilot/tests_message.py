"""Supplier message: reading, the stock effect, draft orders and written replies."""
import json
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from ai_copilot import language, supplier_message
from inventory.models import Product
from procurement.models import PurchaseOrder
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

ASK = "ai_copilot.supplier_message.ask_gemini"


class SupplierMessageTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("message_user", password="pass12345")
        self.workspace = get_user_workspace(user)
        self.client.force_login(user)
        self.late = self._supplier("Slow Parts Co", 10)
        self.backup = self._supplier("Quick Parts Co", 4)
        self.sensor = self._product("Sensor", "S-1", self.late, 20)
        self.cable = self._product("Cable", "C-1", self.late, 5000)
        self._product("Fan", "F-1", self.backup, 500)

    def _supplier(self, name, days, workspace=None):
        return Supplier.objects.create(workspace=workspace or self.workspace, name=name, contact_person="Asha", email="a@example.com",
                                       phone="+91 98765 43210", location="Pune", average_delivery_time=days, reliability_score=Decimal("90"))

    def _product(self, name, sku, supplier, stock):
        return Product.objects.create(workspace=self.workspace, name=name, sku=sku, category="Parts", supplier=supplier, current_stock=stock,
                                      reorder_level=20, unit_price=Decimal("10"), average_daily_demand=Decimal("5"),
                                      supplier_lead_time_days=supplier.average_delivery_time)

    def _read(self, text="Goods 6 days late", reply=None, **files):
        answer = {"return_value": json.dumps(reply)} if reply is not None else {"side_effect": RuntimeError("down")}
        with patch(ASK, **answer) as gemini:
            response = self.client.post(reverse("ai_copilot:message_read"), {"text": text, **files})
        return response, gemini

    def _post(self, name, body):
        return self.client.post(reverse(f"ai_copilot:{name}"), json.dumps(body), content_type="application/json")

    def test_delay_is_turned_into_a_plan(self):
        reply = {"supplier": "Slow Parts Co", "event": "delay", "delay_days": 6, "quote": "6 days late", "language": "en"}
        data = self._read(reply=reply)[0].json()
        self.assertEqual((data["found"]["days"], data["found"]["quote"], data["found"]["by_ai"]), (6, "6 days late", True))
        sensor, cable = data["result"]["items"]
        # 5 a day: 20 units last 4 days. Normal delivery is day 10, now day 16, and the backup arrives on day 4.
        self.assertEqual((sensor["short_before"], sensor["short_now"], sensor["short_planned"]), (30, 60, 0))
        self.assertEqual((sensor["strip_now"], sensor["strip_planned"]), ("1" * 4 + "0" * 12, "1" * 16))
        self.assertEqual([(o["kind"], o["supplier_name"]) for o in sensor["orders"]], [("backup", "Quick Parts Co"), ("usual", "Slow Parts Co")])
        self.assertEqual((cable["name"], cable["status"]), ("Cable", "safe"))
        self.assertIn("60 units short", data["result"]["headline"])
        self.sensor.refresh_from_db()
        self.assertEqual(self.sensor.supplier_lead_time_days, 10)  # reading a message changes no records

    def test_open_orders_of_the_late_supplier_move_too(self):
        from datetime import timedelta

        from django.utils import timezone
        PurchaseOrder.objects.create(workspace=self.workspace, po_number="PO-1", supplier=self.late, product=self.sensor, ordered_quantity=100,
                                     unit_cost=10, total_cost=1000, status=PurchaseOrder.STATUS_SENT,
                                     expected_delivery_date=timezone.localdate() + timedelta(days=3))
        item = supplier_message.work_out("delay", self.late, self.workspace, days=6, skus=["S-1"])["items"][0]
        self.assertEqual((item["short_before"], item["short_now"]), (0, 25))  # the 100 units come on day 9, not day 3

    def test_answers_follow_the_language_of_the_message(self):
        reply = {"supplier": "Slow Parts Co", "event": "delay", "delay_days": 6, "quote": "made up words", "language": "mr"}
        data = self._read("माल ६ दिवस उशिरा येईल", reply)[0].json()
        self.assertIn("उशिरा येईल", data["result"]["headline"])
        self.assertEqual(data["found"]["quote"], "")  # words that are not in the message are never shown

    def test_missing_details_are_asked_not_guessed(self):
        for reply, ask in (({"event": "delay", "delay_days": 6}, "supplier"), ({"event": "delay", "supplier": "Slow Parts Co"}, "days"),
                           ({"event": "delay", "supplier": "Slow Parts Co", "delay_days": "soon"}, "days"),
                           ({"event": "delay", "supplier": "Parts Co", "delay_days": 6}, "supplier"),  # fits two suppliers
                           ({"event": "price_change", "supplier": "Slow Parts Co"}, "percent")):
            self.assertEqual(self._read(reply=reply)[0].json()["result"].get("ask"), ask, reply)
        self.assertEqual(self._read("Happy Diwali", {"event": "other"})[0].json()["result"]["items"], [])

    def test_a_correction_needs_no_ai(self):
        body = {"event": "delay", "supplier_id": self.late.pk, "days": "2", "skus": ["S-1"], "language": "en"}
        with patch(ASK) as gemini:
            item = self._post("message_plan", body).json()["result"]["items"][0]
        gemini.assert_not_called()
        self.assertEqual(item["short_now"], 40)

    def test_no_supply_and_price_change(self):
        gone = supplier_message.work_out("cannot_supply", self.late, self.workspace, skus=["S-1"])["items"][0]
        self.assertEqual(gone["orders"][0]["supplier_name"], "Quick Parts Co")
        dearer = supplier_message.work_out("price_change", self.late, self.workspace, percent=10, skus=["S-1"])["items"][0]
        self.assertEqual((dearer["new_price"], dearer["extra_cost"]), (11.0, dearer["orders"][0]["quantity"]))

    def test_clear_messages_are_read_when_the_ai_is_down(self):
        for text, event, amount, spoken in (
            ("Your order is one week late. Slow Parts Co", "delay", 7, "en"), ("माल १० दिवस उशिरा येईल. Slow Parts Co", "delay", 10, "mr"),
            ("माल 5 दिन देर से आएगा। Slow Parts Co", "delay", 5, "hi"), ("Price up 12% from May. Slow Parts Co", "price_change", 12, "en"),
        ):
            found = self._read(text)[0].json()["found"]
            self.assertEqual((found["event"], found["days"] or found["percent"], found["language"], found["supplier_id"], found["by_ai"]),
                             (event, amount, spoken, self.late.pk, False), text)
        self.assertEqual(self._read("See you on Monday")[0].status_code, 503)

    def test_photo(self):
        photo = SimpleUploadedFile("m.jpg", b"\xff\xd8\xff" + b"0" * 50, content_type="image/jpeg")
        response, gemini = self._read("", {"supplier": "Slow Parts Co", "event": "delay", "delay_days": 6}, photo=photo)
        self.assertEqual(response.json()["found"]["days"], 6)
        self.assertEqual(gemini.call_args.kwargs["image"][1], "image/jpeg")
        response, gemini = self._read("", {}, photo=SimpleUploadedFile("m.jpg", b"not a photo", content_type="image/jpeg"))
        self.assertEqual(response.status_code, 400)
        gemini.assert_not_called()
        self.assertEqual(self._read("  ", {})[0].status_code, 400)

    def test_order_is_only_a_draft(self):
        body = {"product_id": self.sensor.pk, "supplier_id": self.backup.pk, "quantity": 40, "days": 4, "quote": "late"}
        self.assertEqual(self._post("message_order", body).status_code, 200)
        order = PurchaseOrder.objects.get()
        self.assertEqual((order.status, order.ordered_quantity, order.supplier), (PurchaseOrder.STATUS_DRAFT, 40, self.backup))
        for wrong in ({"quantity": 0}, {"quantity": "x"}, {"days": -1}):
            self.assertEqual(self._post("message_order", {**body, **wrong}).status_code, 400)

    def test_other_workspaces_stay_private(self):
        other = get_user_workspace(User.objects.create_user("other_shop", password="pass12345"))
        theirs = self._supplier("Secret Supplies", 5, other)
        body = {"product_id": self.sensor.pk, "supplier_id": theirs.pk, "quantity": 5, "days": 4, "kind": "backup", "language": "en"}
        self.assertEqual(self._post("message_order", body).status_code, 404)
        self.assertEqual(self._post("message_write", body).status_code, 404)
        plan = self._post("message_plan", {"event": "delay", "supplier_id": theirs.pk, "days": 5}).json()["result"]
        self.assertEqual(plan["ask"], "supplier")
        response, gemini = self._read(reply={"supplier": "Secret Supplies", "event": "delay", "delay_days": 5})
        self.assertNotIn("Secret", gemini.call_args.args[0])
        self.assertIsNone(response.json()["found"]["supplier_id"])

    def test_numbers_in_a_reply_come_from_python(self):
        def write(message, wanted="en"):
            with patch(ASK, return_value=json.dumps({"message": message})):
                return supplier_message.write_reply("backup", wanted, self.backup, self.sensor, 40, 4)

        text, by_ai = write("Hi {person}, could you send {quantity} {product} by {date}?")
        self.assertTrue(by_ai)
        self.assertTrue(text.startswith("Hi Asha, could you send 40 Sensor by "))
        for bad in ("Hi {person}, send 90 of {quantity} {product} by {date}", "Hi {person}, send {product} by {date}", "{person} {quantity} {quantity} {product} {date}",
                    "{person} {quantity} {product} {date} {price}", None):
            text, by_ai = write(bad)
            self.assertEqual((by_ai, "40 units of Sensor" in text), (False, True), bad)
        for kind in supplier_message.KINDS:
            for wanted in supplier_message.LANGUAGES:
                with patch(ASK, side_effect=RuntimeError):
                    text, _ = supplier_message.write_reply(kind, wanted, self.backup, self.sensor, 40, 4)
                self.assertTrue("40" in text and "Sensor" in text and "{" not in text, (kind, wanted))

    def test_everything_is_written_in_marathi_too(self):
        language.missing.clear()
        with language.use("mr"):
            for supplier in (self.late, self.backup, self._supplier("New Co", 3)):
                for event, details in (("delay", {"days": 1}), ("delay", {"days": 30}), ("cannot_supply", {}), ("price_change", {"percent": 5}),
                                       ("price_change", {"percent": -5})):
                    self.assertRegex(supplier_message.work_out(event, supplier, self.workspace, **details)["headline"], "[\u0900-\u097F]")
        self.assertEqual(language.missing, set())

    def test_page(self):
        page = self.client.get(reverse("ai_copilot:message"))
        self.assertContains(page, "Read the message")
        self.assertContains(page, "Slow Parts Co")
        self.client.logout()
        for name in ("message", "message_read", "message_plan", "message_order", "message_write"):
            self.assertEqual(self.client.post(reverse(f"ai_copilot:{name}")).status_code, 302)
