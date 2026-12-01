"""Registro de los módulos de compras, inventario, cobranza y servicio en la
exportación/importación CSV."""
import io
import unittest
import zipfile

from app.services import data_transfer as dt

NEW = (
    "suppliers", "supplier_prices", "purchase_orders", "supplier_payments", "stock", "leads", "contracts",
    "tickets", "client_payments", "expenses", "deliveries", "inventory_movements", "commissions",
)
EXPORT_ONLY = ("deliveries", "inventory_movements", "commissions")


class DataTransferModulesTests(unittest.TestCase):
    def test_new_modules_are_registered(self):
        for key in NEW:
            self.assertIn(key, dt.ENTITIES)

    def test_dependencies_come_first(self):
        order = list(dt.ENTITIES)
        self.assertLess(order.index("suppliers"), order.index("supplier_prices"))
        self.assertLess(order.index("supplier_prices"), order.index("purchase_orders"))
        self.assertLess(order.index("purchase_orders"), order.index("supplier_payments"))
        self.assertLess(order.index("quotes"), order.index("contracts"))
        self.assertLess(order.index("contracts"), order.index("tickets"))
        self.assertLess(order.index("quotes"), order.index("client_payments"))

    def test_export_only_cannot_be_imported(self):
        everything = {p for e in dt.ENTITIES.values() for p in (e.view_permission, *e.import_permissions)}
        for key in EXPORT_ONLY:
            self.assertFalse(dt.can_import(dt.ENTITIES[key], everything))
        self.assertTrue(dt.can_import(dt.ENTITIES["suppliers"], everything))

    def test_zip_ignores_export_only_files(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("entregas.csv", "folio\r\n")
            archive.writestr("proveedores.csv", "empresa\r\nACME\r\n")
        found = dt.read_zip(buffer.getvalue())
        self.assertEqual(set(found), {"suppliers"})

    def test_filenames_are_unique(self):
        names = [e.filename for e in dt.ENTITIES.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_templates_have_spanish_headers(self):
        content = dt.template_entity(dt.ENTITIES["client_payments"]).decode("utf-8-sig")
        self.assertTrue(content.startswith("folio,cliente,fecha,monto"))


if __name__ == "__main__":
    unittest.main()
