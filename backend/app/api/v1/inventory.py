"""Inventario: existencias por producto, kárdex y movimientos manuales."""
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import record_event
from app.core.database import get_db
from app.models.inventory import InventoryMovement
from app.models.product import Product
from app.models.user import User
from app.schemas.inventory import (
    CreateMovementRequest,
    MovementResponse,
    StockItem,
    StockResponse,
    StockValueTotal,
    UpdateStockSettingsRequest,
)
from app.security.permissions import require_permission
from app.services import inventory
from app.services.quantities import allows_fractions, ensure_quantity_allowed

router = APIRouter()

TYPE_LABELS = {"in": "una entrada", "out": "una salida", "adjustment": "un ajuste"}


def _product_or_404(db: Session, tenant_id, product_id) -> Product:
    try:
        product_uuid = uuid.UUID(str(product_id))
    except ValueError as exc:
        raise HTTPException(404, "Product not found") from exc
    product = db.query(Product).filter(Product.id == product_uuid, Product.tenant_id == tenant_id).first()
    if not product:
        raise HTTPException(404, "Product not found")
    return product


def _stock_item(product: Product, last_date: date | None) -> StockItem:
    unit = product.measurement_unit
    return StockItem(
        product_id=str(product.id),
        name=product.name,
        sku=product.sku,
        category=product.category.name if product.category else None,
        brand=product.brand.name if product.brand else None,
        unit=product.unit,
        unit_name=unit.name if unit else None,
        allows_fractions=allows_fractions(product),
        status=product.status,
        stock_quantity=product.stock_quantity,
        min_stock=product.min_stock,
        average_cost=product.average_cost,
        cost_currency=product.cost_currency,
        stock_value=inventory.stock_value(product),
        is_low=inventory.is_low(product),
        last_movement_date=last_date,
    )


def serialize_movement(movement: InventoryMovement) -> MovementResponse:
    return MovementResponse(
        id=str(movement.id),
        product_id=str(movement.product_id),
        product_name=movement.product.name,
        product_sku=movement.product.sku,
        movement_type=movement.movement_type,
        source=movement.source,
        quantity=movement.quantity,
        balance_after=movement.balance_after,
        unit_cost=movement.unit_cost,
        currency=movement.currency,
        movement_date=movement.movement_date,
        purchase_order_id=str(movement.purchase_order_id) if movement.purchase_order_id else None,
        delivery_id=str(movement.delivery_id) if movement.delivery_id else None,
        reference=movement.reference,
        notes=movement.notes,
        user_name=(movement.user.full_name or movement.user.email) if movement.user else None,
        created_at=movement.created_at,
    )


@router.get("", response_model=StockResponse)
def list_stock(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("inventory.view")),
):
    """Existencias de todos los productos (los servicios no llevan inventario).

    Incluye los productos inactivos solo si todavía tienen existencias.
    """
    products = (
        db.query(Product)
        .filter(Product.tenant_id == user.tenant_id, Product.item_type == "product")
        .order_by(Product.name)
        .all()
    )
    last_dates = dict(
        db.query(InventoryMovement.product_id, func.max(InventoryMovement.movement_date))
        .filter(InventoryMovement.tenant_id == user.tenant_id)
        .group_by(InventoryMovement.product_id)
        .all()
    )
    items = [
        _stock_item(p, last_dates.get(p.id))
        for p in products
        if p.status == "active" or p.stock_quantity != 0
    ]
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for item in items:
        if item.cost_currency and item.stock_value:
            totals[item.cost_currency] += item.stock_value
    return StockResponse(
        items=items,
        totals=[StockValueTotal(currency=c, value=v) for c, v in sorted(totals.items())],
        low_count=sum(1 for i in items if i.is_low),
        out_of_stock_count=sum(1 for i in items if i.stock_quantity <= 0 and i.status == "active"),
    )


@router.get("/movements", response_model=list[MovementResponse])
def list_movements(
    product_id: uuid.UUID | None = None,
    movement_type: str | None = Query(default=None, pattern="^(in|out|adjustment)$"),
    source: str | None = Query(default=None, pattern="^(purchase_receipt|delivery|manual|count)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(default=300, ge=1, le=2000),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("inventory.view")),
):
    """Kárdex: movimientos del más reciente al más antiguo."""
    query = db.query(InventoryMovement).filter(InventoryMovement.tenant_id == user.tenant_id)
    if product_id:
        query = query.filter(InventoryMovement.product_id == product_id)
    if movement_type:
        query = query.filter(InventoryMovement.movement_type == movement_type)
    if source:
        query = query.filter(InventoryMovement.source == source)
    if date_from:
        query = query.filter(InventoryMovement.movement_date >= date_from)
    if date_to:
        query = query.filter(InventoryMovement.movement_date <= date_to)
    movements = (
        query.order_by(InventoryMovement.movement_date.desc(), InventoryMovement.created_at.desc())
        .limit(limit)
        .all()
    )
    return [serialize_movement(m) for m in movements]


@router.post("/movements", response_model=MovementResponse, status_code=status.HTTP_201_CREATED)
def create_movement(
    payload: CreateMovementRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("inventory.adjust")),
):
    """Entrada, salida o ajuste por conteo capturados a mano."""
    product = _product_or_404(db, user.tenant_id, payload.product_id)
    if payload.movement_type == "adjustment":
        ensure_quantity_allowed(product, payload.quantity)
        quantity = payload.quantity - product.stock_quantity
        if quantity == 0:
            raise HTTPException(
                422, {"code": "NO_DIFFERENCE", "message": "La existencia contada es igual a la registrada."}
            )
        source = "count"
    else:
        quantity = payload.quantity if payload.movement_type == "in" else -payload.quantity
        source = "manual"
    movement = inventory.apply_movement(
        db,
        product,
        quantity,
        movement_type=payload.movement_type,
        source=source,
        tenant_id=user.tenant_id,
        user_id=user.id,
        movement_date=payload.movement_date,
        unit_cost=payload.unit_cost,
        currency=(payload.currency or product.cost_currency or product.currency) if payload.unit_cost is not None else None,
        reference=payload.reference,
        notes=payload.notes,
    )
    db.flush()
    record_event(
        db,
        f"inventory.{payload.movement_type}",
        f"Registró {TYPE_LABELS[payload.movement_type]} de "
        f"{abs(quantity).normalize():f} de «{product.name}» (existencia: {movement.balance_after.normalize():f})",
        tenant_id=user.tenant_id,
        entity="inventory_movements",
        entity_id=movement.id,
        details={"product": product.name, "quantity": str(quantity), "notes": payload.notes},
    )
    db.commit()
    db.refresh(movement)
    return serialize_movement(movement)


@router.patch("/products/{product_id}", response_model=StockItem)
def update_stock_settings(
    product_id: uuid.UUID,
    payload: UpdateStockSettingsRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("inventory.adjust")),
):
    """Existencia mínima: al llegar a ella se avisa para reabastecer."""
    product = _product_or_404(db, user.tenant_id, product_id)
    if not inventory.tracks_stock(product):
        raise HTTPException(422, {"code": "NOT_STOCKABLE", "message": "Los servicios no llevan inventario."})
    ensure_quantity_allowed(product, payload.min_stock, field="min_stock")
    product.min_stock = payload.min_stock
    db.commit()
    db.refresh(product)
    last = (
        db.query(func.max(InventoryMovement.movement_date))
        .filter(InventoryMovement.product_id == product.id)
        .scalar()
    )
    return _stock_item(product, last)
