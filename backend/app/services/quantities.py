"""Reglas de cantidades según la unidad de medida del producto o servicio.

Una unidad puede admitir fracciones (hora, kilo) o solo unidades completas
(pieza, licencia). Esta es la única regla para todo el sistema: cotizaciones,
órdenes de compra, recepción de mercancía, pedido mínimo con el proveedor y,
después, inventario. Los conceptos manuales (sin producto) no tienen unidad y
admiten cualquier cantidad.
"""
from decimal import Decimal

from fastapi import HTTPException

from app.models.product import Product

FRACTIONAL_QUANTITY = "FRACTIONAL_QUANTITY"


def allows_fractions(product: Product | None) -> bool:
    """True si la cantidad de este producto puede llevar decimales."""
    if product is None:
        return True
    unit = product.measurement_unit
    return bool(unit and unit.allows_fractions)


def is_whole(quantity: Decimal) -> bool:
    return quantity == quantity.to_integral_value()


def fractional_message(product: Product, quantity: Decimal) -> str:
    unit = product.measurement_unit
    unit_name = unit.name.lower() if unit else "unidad"
    return (
        f"«{product.name}» se maneja por {unit_name} completa: "
        f"la cantidad {quantity.normalize():f} debe ser un número entero."
    )


def ensure_quantity_allowed(product: Product | None, quantity: Decimal | None, *, field: str = "quantity") -> None:
    """Lanza 422 si la cantidad tiene decimales y la unidad del producto no los admite."""
    if quantity is None or allows_fractions(product) or is_whole(quantity):
        return
    unit = product.measurement_unit
    raise HTTPException(
        status_code=422,
        detail={
            "code": FRACTIONAL_QUANTITY,
            "field": field,
            "product": product.name,
            "unit": unit.name if unit else None,
            "quantity": str(quantity),
            "message": fractional_message(product, quantity),
        },
    )
