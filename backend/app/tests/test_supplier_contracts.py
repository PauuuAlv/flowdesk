import unittest
from decimal import Decimal

from pydantic import ValidationError

from app.core.permissions import PERMISSION_CODES, ROLE_TEMPLATES
from app.schemas.supplier import (
    CreateSupplierRequest,
    SupplierProductPayload,
    UpdateSupplierStatusRequest,
)


class SupplierContractTests(unittest.TestCase):
    def test_supplier_payload_normalizes_text(self):
        payload = CreateSupplierRequest(
            company_name="  Distribuidora   del Centro ",
            tax_id=" dce 010101 ab1 ",
            contact_name="  Laura   Pérez ",
            email="  VENTAS@PROVEEDOR.MX ",
            phone="  ",
        )
        self.assertEqual(payload.company_name, "Distribuidora del Centro")
        self.assertEqual(payload.tax_id, "DCE010101AB1")
        self.assertEqual(payload.contact_name, "Laura Pérez")
        self.assertEqual(str(payload.email), "ventas@proveedor.mx")
        self.assertIsNone(payload.phone)

    def test_optional_fields_accept_blank_values(self):
        payload = CreateSupplierRequest(company_name="Proveedor", tax_id="", email="")
        self.assertIsNone(payload.tax_id)
        self.assertIsNone(payload.email)
        self.assertEqual(payload.payment_terms, "cash")

    def test_credit_terms_require_credit_days(self):
        with self.assertRaises(ValidationError):
            CreateSupplierRequest(company_name="Proveedor", payment_terms="credit")
        payload = CreateSupplierRequest(company_name="Proveedor", payment_terms="credit", credit_days=30)
        self.assertEqual(payload.credit_days, 30)

    def test_credit_days_reset_when_not_credit(self):
        payload = CreateSupplierRequest(company_name="Proveedor", payment_terms="cash", credit_days=15)
        self.assertEqual(payload.credit_days, 0)

    def test_rejects_invalid_email_and_currency(self):
        with self.assertRaises(ValidationError):
            CreateSupplierRequest(company_name="Proveedor", email="correo-invalido")
        with self.assertRaises(ValidationError):
            CreateSupplierRequest(company_name="Proveedor", currency="EUR")

    def test_status_rejects_unknown_values(self):
        with self.assertRaises(ValidationError):
            UpdateSupplierStatusRequest(status="deleted")

    def test_supplier_product_validates_cost_and_quantity(self):
        item = SupplierProductPayload(product_id="x", cost="150.50", supplier_sku="  ABC-1 ")
        self.assertEqual(item.cost, Decimal("150.50"))
        self.assertEqual(item.supplier_sku, "ABC-1")
        with self.assertRaises(ValidationError):
            SupplierProductPayload(product_id="x", cost="-1")
        with self.assertRaises(ValidationError):
            SupplierProductPayload(product_id="x", cost="10", min_order_quantity="0")

    def test_permissions_are_in_catalog_and_templates(self):
        for code in ("suppliers.view", "suppliers.create", "suppliers.update", "suppliers.delete"):
            self.assertIn(code, PERMISSION_CODES)
        templates = {template["key"]: template["permissions"] for template in ROLE_TEMPLATES}
        self.assertIn("suppliers.view", templates["member"])
        self.assertIn("suppliers.view", templates["viewer"])
        self.assertNotIn("suppliers.create", templates["viewer"])


if __name__ == "__main__":
    unittest.main()
