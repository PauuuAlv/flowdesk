from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.currencies import CurrencyCode

ManualMovementType = Literal["in", "out", "adjustment"]


def _clean(value: str | None) -> str | None:
    value = " ".join(value.split()) if value else None
    return value or None


class CreateMovementRequest(BaseModel):
    """Movimiento capturado a mano.

    - in: entrada (devolución de cliente, compra sin orden…); acepta costo.
    - out: salida (merma, consumo interno, garantía…); requiere motivo.
    - adjustment: conteo físico; `quantity` es la existencia contada y el
      sistema registra la diferencia. Requiere motivo.
    """

    product_id: str
    movement_type: ManualMovementType
    quantity: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: CurrencyCode | None = None
    movement_date: date
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("reference", "notes")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        return _clean(value)

    @model_validator(mode="after")
    def check_rules(self):
        if self.movement_type != "adjustment" and self.quantity <= 0:
            raise ValueError("quantity must be greater than 0")
        if self.movement_type in ("out", "adjustment") and not self.notes:
            raise ValueError("notes are required for exits and adjustments")
        if self.movement_type != "in":
            self.unit_cost = None
            self.currency = None
        return self


class UpdateStockSettingsRequest(BaseModel):
    min_stock: Decimal = Field(ge=0, max_digits=14, decimal_places=2)


class StockItem(BaseModel):
    product_id: str
    name: str
    sku: str
    category: str | None
    brand: str | None
    unit: str
    unit_name: str | None
    allows_fractions: bool
    status: str
    stock_quantity: Decimal
    min_stock: Decimal
    average_cost: Decimal | None
    cost_currency: str | None
    stock_value: Decimal
    is_low: bool
    last_movement_date: date | None


class StockValueTotal(BaseModel):
    currency: str
    value: Decimal


class StockResponse(BaseModel):
    items: list[StockItem]
    totals: list[StockValueTotal]
    low_count: int
    out_of_stock_count: int


class MovementResponse(BaseModel):
    id: str
    product_id: str
    product_name: str
    product_sku: str
    movement_type: str
    source: str
    quantity: Decimal
    balance_after: Decimal
    unit_cost: Decimal | None
    currency: str | None
    movement_date: date
    purchase_order_id: str | None
    delivery_id: str | None
    reference: str | None
    notes: str | None
    user_name: str | None
    created_at: datetime
