import unittest
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException

from app.schemas.product_catalog import CreateUnitRequest
from app.services.access_control import PRODUCT_UNIT_TEMPLATES
from app.services.quantities import allows_fractions, ensure_quantity_allowed, is_whole


def _product(fractions: bool, unit_name: str = "Pieza"):
    unit = SimpleNamespace(name=unit_name, allows_fractions=fractions)
    return SimpleNamespace(name="Laptop", measurement_unit=unit)


class QuantityRuleTests(unittest.TestCase):
    def test_whole_numbers_are_detected(self):
        self.assertTrue(is_whole(Decimal("3")))
        self.assertTrue(is_whole(Decimal("3.00")))
        self.assertFalse(is_whole(Decimal("2.5")))
        self.assertFalse(is_whole(Decimal("0.01")))

    def test_whole_unit_rejects_fractions(self):
        with self.assertRaises(HTTPException) as ctx:
            ensure_quantity_allowed(_product(False), Decimal("1.5"))
        detail = ctx.exception.detail
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(detail["code"], "FRACTIONAL_QUANTITY")
        self.assertEqual(detail["unit"], "Pieza")
        self.assertIn("número entero", detail["message"])

    def test_whole_unit_accepts_integers_written_with_decimals(self):
        ensure_quantity_allowed(_product(False), Decimal("4.00"))

    def test_fractional_unit_accepts_decimals(self):
        ensure_quantity_allowed(_product(True, "Hora"), Decimal("1.5"))

    def test_manual_concepts_and_empty_quantities_are_free(self):
        self.assertTrue(allows_fractions(None))
        ensure_quantity_allowed(None, Decimal("0.75"))
        ensure_quantity_allowed(_product(False), None)

    def test_unit_request_defaults_to_whole_units(self):
        unit = CreateUnitRequest(name="Caja", abbreviation="cj", item_type="product")
        self.assertFalse(unit.allows_fractions)

    def test_default_units_only_hour_allows_fractions(self):
        fractional = {key for key, _n, _a, _t, fractions in PRODUCT_UNIT_TEMPLATES if fractions}
        self.assertEqual(fractional, {"hour"})


if __name__ == "__main__":
    unittest.main()
