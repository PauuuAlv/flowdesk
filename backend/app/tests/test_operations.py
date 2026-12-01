"""Reglas de inventario, utilidad/comisiones y permisos de los módulos operativos."""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from pydantic import ValidationError

from app.core.permissions import PERMISSION_CODES, ROLE_TEMPLATES
from app.schemas.delivery import DeliverRequest, DeliveryStatusRequest
from app.schemas.inventory import CreateMovementRequest
from app.services import inventory
from app.services import profitability as service

D = Decimal


class WeightedCostTests(unittest.TestCase):
    def test_first_entry_takes_new_cost(self):
        self.assertEqual(inventory.weighted_cost(D("0"), None, D("5"), D("100")), D("100.00"))

    def test_average_is_weighted_by_quantity(self):
        # 10 a $100 + 30 a $200 = $175 promedio.
        self.assertEqual(inventory.weighted_cost(D("10"), D("100"), D("30"), D("200")), D("175.00"))

    def test_empty_stock_resets_cost(self):
        self.assertEqual(inventory.weighted_cost(D("0"), D("999"), D("2"), D("50")), D("50.00"))


class StockRulesTests(unittest.TestCase):
    def _product(self, **kw):
        values = dict(item_type="product", min_stock=D("5"), stock_quantity=D("5"), average_cost=D("10"))
        values.update(kw)
        return SimpleNamespace(**values)

    def test_services_do_not_track_stock(self):
        self.assertFalse(inventory.tracks_stock(self._product(item_type="service")))
        self.assertFalse(inventory.tracks_stock(None))

    def test_low_when_at_or_below_minimum(self):
        self.assertTrue(inventory.is_low(self._product()))
        self.assertFalse(inventory.is_low(self._product(stock_quantity=D("6"))))
        self.assertFalse(inventory.is_low(self._product(min_stock=D("0"), stock_quantity=D("0"))))

    def test_stock_value(self):
        self.assertEqual(inventory.stock_value(self._product(stock_quantity=D("3"), average_cost=D("12.5"))), D("37.50"))
        self.assertEqual(inventory.stock_value(self._product(average_cost=None)), D("0"))


class MovementRequestTests(unittest.TestCase):
    def test_exit_requires_reason(self):
        with self.assertRaises(ValidationError):
            CreateMovementRequest(product_id="x", movement_type="out", quantity=D("1"), movement_date=date.today())

    def test_entry_requires_positive_quantity(self):
        with self.assertRaises(ValidationError):
            CreateMovementRequest(product_id="x", movement_type="in", quantity=D("0"), movement_date=date.today())

    def test_count_accepts_zero_and_drops_cost(self):
        request = CreateMovementRequest(
            product_id="x", movement_type="adjustment", quantity=D("0"), unit_cost=D("5"),
            movement_date=date.today(), notes="  conteo   anual ",
        )
        self.assertIsNone(request.unit_cost)
        self.assertEqual(request.notes, "conteo anual")


class DeliveryRequestTests(unittest.TestCase):
    def test_receiver_is_required(self):
        with self.assertRaises(ValidationError):
            DeliverRequest(received_by=" ")

    def test_delivered_is_not_a_manual_status(self):
        with self.assertRaises(ValidationError):
            DeliveryStatusRequest(status="delivered")


def _item(item_id, qty, amount, product=None, description="Partida"):
    return SimpleNamespace(id=item_id, quantity=D(qty), amount=D(amount), product=product, product_id=None,
                           description=description)


def _quote(items, currency="MXN", discount="0", owner_rate=None):
    subtotal = sum((i.amount for i in items), D("0")) + D(discount)
    net = subtotal - D(discount)
    return SimpleNamespace(
        items=items, currency=currency, subtotal=subtotal, discount=D(discount),
        total=(net * D("1.16")).quantize(D("0.01")),  # con IVA del 16 %
        owner=SimpleNamespace(commission_rate=owner_rate),
    )


def _collection(amount, status="applied"):
    return SimpleNamespace(amount=D(amount), status=status)


def _order(items, currency="MXN", sequence=1):
    return SimpleNamespace(items=items, currency=currency, prefix="OC", issue_date=date(2026, 1, 1), sequence=sequence)


def _po_item(quote_item_id, qty, cost, description="Concepto"):
    return SimpleNamespace(quote_item_id=quote_item_id, quantity=D(qty), unit_cost=D(cost), description=description)


TENANT = SimpleNamespace(commission_rate=D("10"), commission_basis="profit")


class ProfitabilityTests(unittest.TestCase):
    def test_cost_from_purchase_orders_and_expenses(self):
        quote = _quote([_item("a", "2", "1000")])
        order = _order([_po_item("a", "2", "300")])
        expense = SimpleNamespace(currency="MXN", amount=D("100"), description="Flete")
        op = service.build_operation(quote, TENANT, [order], [expense], None)
        self.assertEqual(op.revenue, D("1000.00"))
        self.assertEqual(op.purchase_cost, D("600.00"))
        self.assertEqual(op.profit, D("300.00"))
        self.assertEqual(op.margin, D("30.0"))
        self.assertEqual(op.commission_amount, D("30.00"))
        self.assertFalse(op.has_missing_cost)

    def test_remaining_quantity_uses_inventory_average_cost(self):
        product = SimpleNamespace(average_cost=D("50"), cost_currency="MXN")
        quote = _quote([_item("a", "3", "600", product)])
        order = _order([_po_item("a", "1", "40")])
        op = service.build_operation(quote, TENANT, [order], [], None)
        self.assertEqual(op.purchase_cost, D("140.00"))
        self.assertEqual(op.lines[0].source, "mixed")

    def test_supplier_offer_is_an_estimate(self):
        product = SimpleNamespace(average_cost=None, cost_currency=None)
        quote = _quote([_item("a", "2", "500", product)])
        quote.items[0].product_id = "p1"
        op = service.build_operation(quote, TENANT, [], [], None, {("p1", "MXN"): D("120")})
        self.assertEqual(op.purchase_cost, D("240.00"))
        self.assertEqual(op.lines[0].source, "estimate")
        self.assertFalse(op.has_missing_cost)
        self.assertTrue(any("estimado" in w for w in op.warnings))

    def test_missing_cost_is_flagged(self):
        op = service.build_operation(_quote([_item("a", "1", "500")]), TENANT, [], [], None)
        self.assertTrue(op.has_missing_cost)
        self.assertEqual(op.purchase_cost, D("0.00"))
        self.assertTrue(op.warnings)

    def test_other_currency_is_not_added(self):
        quote = _quote([_item("a", "1", "500")])
        op = service.build_operation(quote, TENANT, [_order([_po_item("a", "1", "10")], currency="USD")], [], None)
        self.assertEqual(op.purchase_cost, D("0.00"))
        self.assertTrue(any("USD" in w for w in op.warnings))

    def test_unlinked_order_items_add_cost(self):
        quote = _quote([_item("a", "1", "500")])
        order = _order([_po_item("a", "1", "100"), _po_item(None, "1", "25", "Flete del proveedor")])
        op = service.build_operation(quote, TENANT, [order], [], None)
        self.assertEqual(op.purchase_cost, D("125.00"))
        self.assertEqual(op.lines[-1].source, "extra")

    def test_seller_rate_and_sales_basis(self):
        tenant = SimpleNamespace(commission_rate=D("10"), commission_basis="sales")
        quote = _quote([_item("a", "1", "1000")], owner_rate=D("5"))
        op = service.build_operation(quote, tenant, [_order([_po_item("a", "1", "900")])], [], None)
        self.assertEqual(op.commission_base, D("1000.00"))
        self.assertEqual(op.commission_amount, D("50.00"))

    def test_loss_means_no_commission(self):
        quote = _quote([_item("a", "1", "100")])
        op = service.build_operation(quote, TENANT, [_order([_po_item("a", "1", "300")])], [], None)
        self.assertEqual(op.commission_amount, D("0.00"))
        self.assertEqual(op.commission_status, "none")

    def test_paid_commission_is_frozen(self):
        quote = _quote([_item("a", "1", "1000")])
        payment = SimpleNamespace(rate=D("8"), basis="profit", base_amount=D("900"), amount=D("72"))
        op = service.build_operation(quote, TENANT, [], [], payment)
        self.assertEqual(op.commission_amount, D("72"))
        self.assertEqual(op.commission_status, "paid")


class CollectionTests(unittest.TestCase):
    """Utilidad realizada y comisión condicionada a que la venta esté cobrada."""

    def _op(self, collected=()):
        quote = _quote([_item("a", "1", "1000")])  # total con IVA 1160
        order = _order([_po_item("a", "1", "600")])
        return service.build_operation(quote, TENANT, [order], [], None, None, [_collection(x) for x in collected])

    def test_no_collection_means_commission_waits(self):
        op = self._op()
        self.assertEqual(op.commission_amount, D("40.00"))
        self.assertEqual(op.commission_status, "awaiting_collection")
        self.assertEqual(op.balance, D("1160.00"))
        self.assertEqual(op.realized_profit, D("-600.00"))

    def test_partial_collection_is_proportional_without_tax(self):
        op = self._op(["580"])
        self.assertEqual(op.collection_status, "partial")
        self.assertEqual(op.collected_net, D("500.00"))
        self.assertEqual(op.realized_profit, D("-100.00"))
        self.assertEqual(op.commission_status, "awaiting_collection")

    def test_fully_collected_commission_can_be_paid(self):
        op = self._op(["580", "580"])
        self.assertEqual(op.collection_status, "paid")
        self.assertEqual(op.realized_profit, op.profit)
        self.assertEqual(op.commission_status, "pending")

    def test_voided_collections_do_not_count(self):
        quote = _quote([_item("a", "1", "1000")])
        op = service.build_operation(quote, TENANT, [], [], None, None, [_collection("1160", "voided")])
        self.assertEqual(op.collected, D("0.00"))
        self.assertEqual(op.collection_status, "unpaid")


class ReceivableRulesTests(unittest.TestCase):
    def _quote(self, terms, days=0):
        q = _quote([_item("a", "1", "100")])
        q.issue_date = date(2026, 11, 1)
        q.client = SimpleNamespace(payment_terms=terms, credit_days=days)
        return q

    def test_due_dates(self):
        from app.services import receivables
        self.assertEqual(receivables.due_date(self._quote("advance"), date(2026, 11, 10)), date(2026, 11, 1))
        self.assertEqual(receivables.due_date(self._quote("cash"), date(2026, 11, 10)), date(2026, 11, 10))
        self.assertIsNone(receivables.due_date(self._quote("cash"), None))
        self.assertEqual(receivables.due_date(self._quote("credit", 30), date(2026, 11, 10)), date(2026, 12, 10))
        self.assertEqual(receivables.due_date(self._quote("credit", 15), None), date(2026, 11, 16))


class PermissionTests(unittest.TestCase):
    NEW = (
        "inventory.view", "inventory.adjust", "deliveries.view", "deliveries.create", "deliveries.update",
        "profitability.view", "expenses.manage", "commissions.manage", "reports.view",
    )

    def test_catalog_and_templates(self):
        for code in self.NEW:
            self.assertIn(code, PERMISSION_CODES)
        templates = {t["key"]: t["permissions"] for t in ROLE_TEMPLATES}
        self.assertTrue(set(self.NEW) <= set(templates["admin"]))
        self.assertIn("inventory.view", templates["member"])
        self.assertIn("deliveries.view", templates["member"])
        self.assertNotIn("profitability.view", templates["member"])
        self.assertIn("reports.view", templates["viewer"])
        self.assertNotIn("inventory.adjust", templates["viewer"])


if __name__ == "__main__":
    unittest.main()
