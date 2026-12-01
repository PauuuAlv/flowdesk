"""Reglas de inventario: existencias, costo promedio y movimientos.

Todo cambio de existencias pasa por `apply_movement`, que:
- valida que la cantidad respete la unidad (sin fracciones si no se permiten),
- bloquea la fila del producto para que dos movimientos simultáneos no se
  pisen,
- impide quedar en negativo (no se entrega lo que no hay),
- recalcula el costo promedio ponderado en las entradas con costo,
- deja el movimiento con el saldo resultante (kárdex).
"""
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.services.quantities import ensure_quantity_allowed

ZERO = Decimal("0")
MONEY = Decimal("0.01")


def tracks_stock(product: Product | None) -> bool:
    """Solo los productos llevan existencias; los servicios no."""
    return bool(product) and product.item_type == "product"


def is_low(product: Product) -> bool:
    return tracks_stock(product) and product.min_stock > ZERO and product.stock_quantity <= product.min_stock


def weighted_cost(stock: Decimal, cost: Decimal | None, quantity: Decimal, unit_cost: Decimal) -> Decimal:
    """Costo promedio tras una entrada. Si no había existencias, manda el costo nuevo."""
    if stock <= ZERO or cost is None:
        return unit_cost.quantize(MONEY)
    return ((stock * cost + quantity * unit_cost) / (stock + quantity)).quantize(MONEY)


def apply_movement(
    db: Session,
    product: Product,
    quantity: Decimal,
    *,
    movement_type: str,
    source: str,
    tenant_id,
    user_id=None,
    movement_date: date,
    unit_cost: Decimal | None = None,
    currency: str | None = None,
    purchase_order_id=None,
    delivery_id=None,
    reference: str | None = None,
    notes: str | None = None,
) -> InventoryMovement:
    """Registra un movimiento con signo (positivo entra, negativo sale)."""
    if not tracks_stock(product):
        raise HTTPException(422, {"code": "NOT_STOCKABLE", "message": "Los servicios no llevan inventario."})
    if quantity == ZERO:
        raise HTTPException(422, {"code": "ZERO_QUANTITY", "message": "La cantidad no puede ser cero."})
    ensure_quantity_allowed(product, abs(quantity))

    # Solo se bloquea la fila del producto (no las tablas de su unidad, marca…).
    locked = (
        db.query(Product)
        .filter(Product.id == product.id)
        .populate_existing()
        .with_for_update(of=Product)
        .one()
    )
    balance = locked.stock_quantity + quantity
    if balance < ZERO:
        raise HTTPException(
            409,
            {
                "code": "INSUFFICIENT_STOCK",
                "product": locked.name,
                "available": str(locked.stock_quantity),
                "requested": str(abs(quantity)),
            },
        )
    if quantity > ZERO and unit_cost is not None:
        # No se promedian costos de monedas distintas: si la moneda cambia,
        # el costo promedio se reinicia solo cuando ya no hay existencias.
        if locked.cost_currency in (None, currency) or locked.stock_quantity <= ZERO:
            locked.average_cost = weighted_cost(locked.stock_quantity, locked.average_cost, quantity, unit_cost)
            locked.cost_currency = currency
    locked.stock_quantity = balance

    movement = InventoryMovement(
        tenant_id=tenant_id,
        product_id=locked.id,
        movement_type=movement_type,
        source=source,
        quantity=quantity,
        balance_after=balance,
        unit_cost=unit_cost,
        currency=currency if unit_cost is not None else None,
        movement_date=movement_date,
        purchase_order_id=purchase_order_id,
        delivery_id=delivery_id,
        user_id=user_id,
        reference=reference,
        notes=notes,
    )
    db.add(movement)
    return movement


def stock_value(product: Product) -> Decimal:
    if product.average_cost is None or product.stock_quantity <= ZERO:
        return ZERO
    return (product.stock_quantity * product.average_cost).quantize(MONEY)
