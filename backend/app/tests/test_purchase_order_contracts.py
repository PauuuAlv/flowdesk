import unittest
from datetime import date
from decimal import Decimal

from pydantic import ValidationError

from app.core.permissions import PERMISSION_CODES, ROLE_TEMPLATES
from app.schemas.purchase_order import (
    PurchaseOrderItemRequest,
    ReceivePurchaseOrderRequest,
    SavePurchaseOrderRequest,
    UpdatePurchaseOrderStatusRequest,
    calculate_totals,
)


def _item(**overrides):
    values = {"description": "Laptop", "quantity": "2", "unit_cost": "100.00"}
    values.update(overrides)
    return PurchaseOrderItemRequest(**values)


class PurchaseOrderContractTests(unittest.TestCase):
    def test_totals_apply_tax_per_item(self):
        items = [_item(tax_rate="16"), _item(description="Servicio exento", quantity="1", unit_cost="50", tax_rate="0")]
        subtotal, tax, total = calculate_totals(items)
        self.assertEqual(subtotal, Decimal("250.00"))
        self.assertEqual(tax, Decimal("32.00"))
        self.assertEqual(total, Decimal("282.00"))

    def test_totals_round_to_cents(self):
        subtotal, tax, total = calculate_totals([_item(quantity="3", unit_cost="33.33", tax_rate="16")])
        self.assertEqual((subtotal, tax, total), (Decimal("99.99"), Decimal("16.00"), Decimal("115.99")))

    def test_item_defaults_and_normalization(self):
        item = _item(description="  Laptop   15 pulgadas ", supplier_sku="  ")
        self.assertEqual(item.description, "Laptop 15 pulgadas")
        self.assertIsNone(item.supplier_sku)
        self.assertEqual(item.tax_rate, Decimal("16"))

    def test_item_rejects_invalid_values(self):
        with self.assertRaises(ValidationError):
            _item(quantity="0")
        with self.assertRaises(ValidationError):
            _item(unit_cost="-1")
        with self.assertRaises(ValidationError):
            _item(tax_rate="101")

    def test_order_requires_items_and_valid_dates(self):
        base = {"supplier_id": "x", "issue_date": date(2026, 11, 10)}
        with self.assertRaises(ValidationError):
            SavePurchaseOrderRequest(**base, items=[])
        with self.assertRaises(ValidationError):
            SavePurchaseOrderRequest(**base, expected_date=date(2026, 11, 1), items=[_item()])
        order = SavePurchaseOrderRequest(**base, notes="  ", items=[_item()])
        self.assertIsNone(order.notes)

    def test_status_only_allows_send_or_cancel(self):
        self.assertEqual(UpdatePurchaseOrderStatusRequest(status="sent").status, "sent")
        for value in ("received", "partial", "draft"):
            with self.assertRaises(ValidationError):
                UpdatePurchaseOrderStatusRequest(status=value)

    def test_receive_requires_positive_quantities(self):
        with self.assertRaises(ValidationError):
            ReceivePurchaseOrderRequest(items=[{"item_id": "x", "quantity": "0"}])
        with self.assertRaises(ValidationError):
            ReceivePurchaseOrderRequest(items=[])

    def test_permissions_are_in_catalog_and_templates(self):
        codes = ("view", "create", "update", "status", "receive")
        for code in codes:
            self.assertIn(f"purchase_orders.{code}", PERMISSION_CODES)
        templates = {template["key"]: template["permissions"] for template in ROLE_TEMPLATES}
        self.assertIn("purchase_orders.view", templates["member"])
        self.assertIn("purchase_orders.view", templates["viewer"])
        self.assertNotIn("purchase_orders.receive", templates["viewer"])


if __name__ == "__main__":
    unittest.main()
