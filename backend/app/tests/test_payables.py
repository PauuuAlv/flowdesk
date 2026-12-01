import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from pydantic import ValidationError

from app.core.permissions import PERMISSION_CODES, ROLE_TEMPLATES
from app.schemas.supplier_payment import CreateSupplierPaymentRequest, VoidSupplierPaymentRequest
from app.services import payables


def _order(**overrides):
    values = dict(
        status="sent",
        payment_terms="cash",
        credit_days=0,
        issue_date=date(2026, 11, 1),
        expected_date=date(2026, 11, 5),
        total=Decimal("1160.00"),
        payments=[],
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _payment(amount: str, status: str = "applied"):
    return SimpleNamespace(amount=Decimal(amount), status=status)


class DueDateTests(unittest.TestCase):
    def test_credit_counts_from_expected_delivery(self):
        order = _order(payment_terms="credit", credit_days=30)
        self.assertEqual(payables.due_date(order), date(2026, 12, 5))

    def test_credit_without_expected_date_counts_from_issue(self):
        order = _order(payment_terms="credit", credit_days=15, expected_date=None)
        self.assertEqual(payables.due_date(order), date(2026, 11, 16))

    def test_cash_is_due_on_delivery(self):
        self.assertEqual(payables.due_date(_order()), date(2026, 11, 5))

    def test_advance_is_due_on_issue(self):
        self.assertEqual(payables.due_date(_order(payment_terms="advance")), date(2026, 11, 1))


class BalanceTests(unittest.TestCase):
    def test_only_applied_payments_count(self):
        order = _order(payments=[_payment("500"), _payment("300", "voided")])
        self.assertEqual(payables.paid_amount(order), Decimal("500"))
        self.assertEqual(payables.balance(order), Decimal("660.00"))
        self.assertEqual(payables.payment_status(order), "partial")

    def test_statuses(self):
        self.assertEqual(payables.payment_status(_order()), "unpaid")
        self.assertEqual(payables.payment_status(_order(payments=[_payment("1160")])), "paid")
        self.assertEqual(payables.payment_status(_order(status="draft")), "not_payable")
        self.assertEqual(payables.payment_status(_order(status="cancelled")), "not_payable")

    def test_days_overdue(self):
        order = _order(payment_terms="advance")
        self.assertEqual(payables.days_overdue(order, date(2026, 11, 11)), 10)
        self.assertEqual(payables.days_overdue(order, date(2026, 10, 30)), 0)
        paid = _order(payment_terms="advance", payments=[_payment("1160")])
        self.assertEqual(payables.days_overdue(paid, date(2026, 11, 11)), 0)
        self.assertEqual(payables.days_overdue(_order(status="draft"), date(2026, 12, 31)), 0)


class PaymentContractTests(unittest.TestCase):
    def test_payment_requires_positive_amount_and_known_method(self):
        with self.assertRaises(ValidationError):
            CreateSupplierPaymentRequest(payment_date=date(2026, 11, 1), amount="0")
        with self.assertRaises(ValidationError):
            CreateSupplierPaymentRequest(payment_date=date(2026, 11, 1), amount="10", method="bitcoin")
        payment = CreateSupplierPaymentRequest(payment_date=date(2026, 11, 1), amount="10.50", reference="  SPEI   12 ")
        self.assertEqual(payment.method, "transfer")
        self.assertEqual(payment.reference, "SPEI 12")

    def test_void_requires_reason(self):
        with self.assertRaises(ValidationError):
            VoidSupplierPaymentRequest(reason=" ")

    def test_permissions(self):
        for code in ("payments.view", "payments.create", "payments.void"):
            self.assertIn(code, PERMISSION_CODES)
        templates = {t["key"]: t["permissions"] for t in ROLE_TEMPLATES}
        self.assertIn("payments.view", templates["viewer"])
        self.assertNotIn("payments.create", templates["viewer"])
        self.assertNotIn("payments.view", templates["member"])


class ReceiptTests(unittest.TestCase):
    def test_filename_drops_folders_and_control_chars(self):
        from app.api.v1.supplier_payments import _clean_filename
        self.assertEqual(_clean_filename("../../etc/trans\x00fer.pdf", ".pdf"), "transfer.pdf")
        self.assertEqual(_clean_filename("", ".png"), "comprobante.png")

    def test_receipt_types(self):
        from app.services.file_storage import ALLOWED_TYPES
        self.assertEqual(set(ALLOWED_TYPES), {"application/pdf", "image/jpeg", "image/png", "image/webp"})


class PayableNotificationTests(unittest.TestCase):
    def _run(self, orders, permissions=("payments.view",), today=date(2026, 11, 10)):
        from app.services import notifications
        from app.models.notification import Notification
        db = mock.MagicMock()
        self.stale = [SimpleNamespace(event_key="payable:pagada:overdue", is_read=False),
                      SimpleNamespace(event_key="payable:vencida:overdue", is_read=False)]

        def query(model):
            result = mock.MagicMock()
            result.filter.return_value.all.return_value = self.stale if model is Notification else orders
            return result

        db.query.side_effect = query
        added = []
        with mock.patch("app.services.access_control.get_user_permission_codes", return_value=list(permissions)), \
                mock.patch.object(payables, "local_today", return_value=today):
            notifications.add_payable_notifications(db, SimpleNamespace(tenant_id="t", id="u"), lambda *a: added.append(a))
        return added

    def _po(self, **kw):
        return _order(id=kw.pop("id", "o1"), prefix="OC", sequence=7, currency="MXN",
                      supplier=SimpleNamespace(company_name="Syscom"), **kw)

    def test_overdue_and_due_soon(self):
        added = self._run([
            self._po(id="vencida", expected_date=date(2026, 11, 8)),
            self._po(id="manana", expected_date=date(2026, 11, 11)),
            self._po(id="lejana", expected_date=date(2026, 11, 30)),
        ])
        kinds = {a[0]: a[1] for a in added}
        self.assertEqual(kinds, {"payable:vencida:overdue": "payable_overdue", "payable:manana:due": "payable_due_soon"})
        self.assertIn("vence mañana", added[1][3])
        # El aviso de una orden que ya no tiene saldo se marca como leído.
        self.assertEqual([n.is_read for n in self.stale], [True, False])

    def test_paid_orders_and_users_without_permission(self):
        paid = self._po(expected_date=date(2026, 11, 1), payments=[_payment("1160.00")])
        self.assertEqual(self._run([paid]), [])
        self.assertEqual(self._run([self._po(expected_date=date(2026, 11, 1))], permissions=()), [])


if __name__ == "__main__":
    unittest.main()
